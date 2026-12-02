#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Validate the built overlays and look for weak points.

For every overlay in the build directory, and every addon (.dtba) on every
connector a connectors overlay adds:
- rebuild it with the kernel's default dtc warnings
- apply it to its base (and to the overlay its name extends, e.g. a
  carrier-media-camera overlay goes on top of carrier-media)
- dt-validate the result against the kernel bindings, reporting only the
  issues the overlay adds
- check every compatible it adds has a binding, a driver and, with
  --config, that the driver is enabled
- check what it adds against the tree it lands in: pins already used by
  another node, bus addresses already taken, devices under a disabled bus

Then across overlays of the same board: pins, bus addresses and properties
that two overlays set differently, so they cannot be applied together.

Needs dtc, fdtoverlay (fdtaddon for addons) and pylibfdt; dt-validate/dt-mk-schema (dtschema)
for the schema check. The driver and binding checks need a kernel tree
with drivers/, sound/ and Documentation/devicetree/bindings; they are
skipped when those are missing.
"""

import argparse
import concurrent.futures
import functools
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import defaultdict

import libfdt

# Base DTB per board prefix, first one present in the build directory wins.
BASES = {
    "qrb2210-arduino-imola": ["qrb2210-arduino-imola-base.dtb", "qrb2210-arduino-imola.dtb"],
    "monaco-arduino-monza": ["monaco-arduino-monza.dtb"],
}

# The kernel's default warnings, from scripts/Makefile.dtbs.
DTC_WARN = ["-Wno-unique_unit_address", "-Wno-unit_address_vs_reg",
            "-Wno-avoid_unnecessary_addr_size", "-Wno-alias_paths",
            "-Wno-interrupt_map", "-Wno-simple_bus_reg"]

# Properties whose cells are phandles plus arguments; their phandles are
# compared as node paths, since each applied tree numbers phandles itself.
PHANDLE_PROPS = re.compile(r"^(pinctrl-\d+|.*-supply|clocks|assigned-clocks|sound-dai|"
                           r"remote-endpoint|interrupt-parent|interrupts-extended|"
                           r"cooling-device|trip|phys|dmas|iommus|power-domains|"
                           r"interconnects|resets|.*-gpios?|gpios|io-channels)$")
NOT_GPIO = {"gpio-ranges", "gpio-line-names", "gpio-reserved-ranges", "gpio-map",
            "gpio-map-mask", "gpio-map-pass-thru"}

problems = defaultdict(list)    # overlay -> [(level, text)]


def report(name, level, text):
    problems[name].append((level, text))


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


class Tree:
    """A DTB unflattened into {path: {prop: bytes}} with phandle lookups."""

    def __init__(self, path):
        with open(path, "rb") as f:
            fdt = libfdt.Fdt(f.read())
        self.nodes, self.by_phandle = {}, {}
        off, depth = 0, 0
        stack = []
        while True:
            name = fdt.get_name(off)
            del stack[depth:]
            stack.append(name)
            p = "/" + "/".join(stack[1:])
            props = {}
            poff = fdt.first_property_offset(off, [libfdt.FDT_ERR_NOTFOUND])
            while poff >= 0:
                prop = fdt.get_property_by_offset(poff)
                props[prop.name] = bytes(prop)
                poff = fdt.next_property_offset(poff, [libfdt.FDT_ERR_NOTFOUND])
            self.nodes[p] = props
            if "phandle" in props:
                self.by_phandle[cells(props["phandle"])[0]] = p
            off, depth = fdt.next_node(off, depth, [libfdt.FDT_ERR_NOTFOUND])
            if off < 0 or depth < 0:    # past the root's end node
                break
        # path -> label, the shortest when a node has several
        self.label_of = {}
        for label, path in sorted(self.nodes.get("/__symbols__", {}).items(),
                                  key=lambda kv: -len(kv[0])):
            self.label_of[path.rstrip(b"\0").decode()] = label

    def enabled(self, path):
        while path:
            if self.nodes.get(path, {}).get("status", b"okay\0") not in (b"okay\0", b"ok\0"):
                return False
            path = path.rpartition("/")[0]
        return True

    def disabled_ancestor(self, path):
        path = path.rpartition("/")[0]
        while path:
            if self.nodes.get(path, {}).get("status", b"okay\0") not in (b"okay\0", b"ok\0"):
                return path
            path = path.rpartition("/")[0]
        return None

    def ncells(self, path, name):
        v = self.nodes.get(path, {}).get(name)
        return cells(v)[0] if v else None

    def name(self, path):
        """The path relative to the nearest labelled node, as &label/child."""
        head, rest = path, ""
        while head and head not in self.label_of:
            head, _, tail = head.rpartition("/")
            rest = "/" + tail + rest
        return "&" + self.label_of[head] + rest if head else path

    def norm(self, prop, value):
        """A value comparable across trees: phandles become node paths."""
        if PHANDLE_PROPS.match(prop) and len(value) % 4 == 0:
            return tuple(self.by_phandle.get(c, c) for c in cells(value))
        return value

    def pin_users(self):
        """{(controller, pin): {node}}: GPIOs and pinctrl pins used by enabled nodes."""
        users = defaultdict(set)
        for path, props in self.nodes.items():
            if path.startswith("/__") or not self.enabled(path):
                continue
            for prop, value in props.items():
                if prop in NOT_GPIO:
                    continue
                if prop == "gpios" or prop.endswith("-gpios") or prop.endswith("-gpio"):
                    for ctrl, args in self.specifiers(value, "#gpio-cells"):
                        users[(ctrl, args[0])].add(path)
                elif prop == "interrupts-extended":
                    for ctrl, args in self.specifiers(value, "#interrupt-cells"):
                        users[(ctrl, args[0])].add(path)
                elif prop == "gpio-map":
                    n = self.ncells(path, "#gpio-cells") or 2
                    c = cells(value)
                    while len(c) > n:
                        ctrl = self.by_phandle.get(c[n])
                        pn = self.ncells(ctrl, "#gpio-cells") or 2
                        users[(ctrl, c[n + 1])].add(path)
                        c = c[n + 1 + pn:]
                elif prop.startswith("pinctrl-") and prop[8:].isdigit():
                    for state in map(self.by_phandle.get, cells(value)):
                        for ctrl, pin in self.state_pins(state):
                            users[(ctrl, pin)].add(path)
        return users

    def specifiers(self, value, cellprop):
        c = cells(value)
        while c:
            ctrl = self.by_phandle.get(c[0])
            n = self.ncells(ctrl, cellprop) if ctrl else None
            if n is None:
                return
            yield ctrl, c[1:1 + n]
            c = c[1 + n:]

    def state_pins(self, state):
        """Pins of a pinctrl state node and its subnodes, with their controller."""
        if not state:
            return
        ctrl = state
        while ctrl and "gpio-controller" not in self.nodes.get(ctrl, {}):
            ctrl = ctrl.rpartition("/")[0]
        for path, props in self.nodes.items():
            if (path == state or path.startswith(state + "/")) and "pins" in props:
                for pin in props["pins"].split(b"\0")[:-1]:
                    pin = pin.decode()
                    yield ctrl or state, int(pin[4:]) if re.fullmatch(r"gpio\d+", pin) else pin


def cells(b):
    return [int.from_bytes(b[i:i + 4], "big") for i in range(0, len(b) - len(b) % 4, 4)]


def compatibles(tree, paths):
    """(node, [compatible, ...]) for the nodes that have one."""
    for p in paths:
        c = tree.nodes[p].get("compatible", b"").split(b"\0")[:-1]
        if c:
            yield p, [x.decode() for x in c]


class Kernel:
    """Bindings, drivers and Kconfig symbols from a kernel tree."""

    def __init__(self, src):
        self.src = src
        self.bindings = os.path.join(src, "Documentation/devicetree/bindings")
        self.has_bindings = os.path.isdir(self.bindings)
        self.has_drivers = os.path.isdir(os.path.join(src, "drivers"))
        self.cache = {}

    def grep(self, pattern, dirs, include):
        key = (pattern, tuple(dirs))
        if key not in self.cache:
            r = run(["grep", "-rlE", pattern, *include, *dirs])
            self.cache[key] = sorted(r.stdout.split())
        return self.cache[key]

    def binding(self, compat):
        # binding enums list compatibles unquoted
        c = re.escape(compat)
        return self.grep(f"(^|[^-a-z0-9,._]){c}($|[^-a-z0-9,._])", [self.bindings],
                         ["--include=*.yaml", "--include=*.txt"])

    def drivers(self, compat):
        dirs = [os.path.join(self.src, d) for d in ("drivers", "sound")]
        return self.grep(f'"{re.escape(compat)}"', [d for d in dirs if os.path.isdir(d)],
                         ["--include=*.c"])

    def kconfig(self, cfile):
        """The CONFIG_ symbols that build cfile, from the Makefile next to it."""
        d, obj = os.path.split(cfile)
        obj = obj[:-2] + ".o"
        try:
            text = open(os.path.join(d, "Makefile")).read().replace("\\\n", " ")
        except OSError:
            return set()
        syms, objs = set(), {obj}
        for _ in range(3):  # follow composite objects: foo-y := bar.o
            for line in text.splitlines():
                m = re.match(r"\s*([\w-]+?)-(?:objs|y|\$\(CONFIG_\w+\))\s*[:+]?=\s*(.*)", line)
                if m and objs & set(m.group(2).split()) and not m.group(1).startswith("obj"):
                    objs.add(m.group(1) + ".o")
        for line in text.splitlines():
            m = re.match(r"\s*obj-\$\((CONFIG_\w+)\)\s*[:+]?=\s*(.*)", line)
            if m and objs & set(m.group(2).split()):
                syms.add(m.group(1))
        return syms


def load_config(files):
    conf = {}
    for f in files:
        for line in open(f):
            m = re.match(r"(CONFIG_\w+)=(\S+)", line)
            if m:
                conf[m.group(1)] = m.group(2)
            m = re.match(r"# (CONFIG_\w+) is not set", line)
            if m:
                conf[m.group(1)] = "n"
    return conf


@functools.lru_cache(maxsize=None)  # the bases are validated once
def schema_issues(dtb, schema):
    r = run(["dt-validate", "-s", schema, dtb])
    return {l.split(": ", 1)[-1].strip() for l in (r.stdout + r.stderr).splitlines()
            if l.strip() and not l.startswith("\tfrom schema")}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build", default="build", help="build directory (default: build)")
    ap.add_argument("--kernel", default=".kernel", help="kernel tree (default: .kernel)")
    ap.add_argument("--config", action="append", default=[],
                    help=".config or config fragment(s) to check the drivers against")
    ap.add_argument("--dtc", default="dtc")
    ap.add_argument("--fdtoverlay", default="fdtoverlay")
    ap.add_argument("--fdtaddon", help="fdtaddon, to check the addons (.dtba)")
    ap.add_argument("--no-schema", action="store_true", help="skip dt-validate")
    ap.add_argument("-j", type=int, default=os.cpu_count())
    args = ap.parse_args()

    B, kernel = args.build, Kernel(args.kernel)
    out = os.path.join(B, "check")
    os.makedirs(out, exist_ok=True)
    conf = load_config(args.config)

    schema = None
    if not args.no_schema:
        if not shutil.which("dt-validate"):
            print("note: dt-validate not found, schema check skipped")
        elif not kernel.has_bindings:
            print(f"note: no bindings in {args.kernel}, schema check skipped")
        else:
            schema = os.path.join(out, "schema.json")
            if not os.path.exists(schema):
                r = run(["dt-mk-schema", "-j", "-o", schema, kernel.bindings])
                if r.returncode:
                    print("note: dt-mk-schema failed, schema check skipped\n" + r.stderr[-500:])
                    schema = None
    if not kernel.has_drivers:
        print(f"note: no drivers in {args.kernel}, driver and config checks skipped")

    overlays = sorted(f[:-5] for f in os.listdir(B) if f.endswith(".dtbo"))
    base_of, parent_of = {}, {}
    for o in overlays:
        board = next((b for b in BASES if o.startswith(b)), None)
        base = next((f for f in BASES.get(board, []) if os.path.exists(os.path.join(B, f))), None)
        if not base:
            report(o, "ERROR", "no base DTB for this board")
            continue
        base_of[o] = base
        parents = [p for p in overlays if o.startswith(p + "-") and len(p) > len(board)]
        parent_of[o] = max(parents, key=len) if parents else None

    def chain(o):
        return (chain(parent_of[o]) if parent_of.get(o) else []) + [o]

    def v17(dtb):
        """dtb, or a version 17 copy of it: pylibfdt and dt-validate cannot read 18."""
        with open(dtb, "rb") as f:
            if int.from_bytes(f.read(24)[20:], "big") <= 17:
                return dtb
        # threads convert the same base at once: write aside, then rename
        tmp = f"{dtb}.v17.{threading.get_ident()}"
        r = run([args.dtc, "-q", "-I", "dtb", "-O", "dtb", "-V", "17", "-o", tmp, dtb])
        if r.returncode:
            raise RuntimeError(f"{args.dtc} cannot convert it to version 17: "
                               + (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1])
        os.replace(tmp, dtb + ".v17")
        return dtb + ".v17"

    def compare(name, ctx, res):
        """(name, tree before, tree after), with the schema issues it adds reported."""
        try:
            ctx, res = v17(ctx), v17(res)
        except RuntimeError as e:
            report(name, "ERROR", str(e))
            return None
        if schema:
            for issue in sorted(schema_issues(res, schema) - schema_issues(ctx, schema)):
                report(name, "WARN", "schema: " + issue)
        return name, Tree(ctx), Tree(res)

    def dtc_warnings(name, tmp, *flags):
        """dtc warnings, on the preprocessed source the Makefile keeps."""
        if os.path.exists(tmp):
            r = run([args.dtc, *flags, *DTC_WARN, "-I", "dts", "-O", "dtb", "-o", os.devnull, tmp])
            for l in r.stderr.splitlines():
                if "Warning" in l or "Error" in l:
                    report(name, "WARN", "dtc: " + l.split(": ", 1)[-1])

    def check(o):
        dtc_warnings(o, os.path.join(B, o + ".dtso.tmp"), "-@")

        ctx = os.path.join(B, base_of[o])
        steps = chain(o)
        if len(steps) > 1:
            ctx = os.path.join(out, o + ".ctx.dtb")
            r = run([args.fdtoverlay, "-i", os.path.join(B, base_of[o]), "-o", ctx,
                     *[os.path.join(B, s + ".dtbo") for s in steps[:-1]]])
            if r.returncode:
                report(o, "ERROR", "parent overlays do not apply: " + r.stderr.strip())
                return None
        res = os.path.join(out, o + ".dtb")
        r = run([args.fdtoverlay, "-i", ctx, "-o", res, os.path.join(B, o + ".dtbo")])
        if r.returncode:
            report(o, "ERROR", "does not apply: " + r.stderr.strip())
            return None
        return compare(o, ctx, res)

    with concurrent.futures.ThreadPoolExecutor(args.j) as ex:
        results = [r for r in ex.map(check, list(base_of)) if r]

    # Addons: each one on every connector node an overlay adds at the root.
    addons = sorted(f[:-5] for f in os.listdir(B) if f.endswith(".dtba"))
    if addons and not args.fdtaddon:
        print("note: no --fdtaddon, addons skipped")
        addons = []
    items = []
    for o, before, after in results:
        for node in sorted(p for p in after.nodes if p not in before.nodes
                           and p.count("/") == 1 and p.endswith("-connector")):
            for a in addons:
                name = f"{a} on {o}{node}"
                base_of[name], parent_of[name] = base_of[o], o
                items.append((name, a, o, node))

    def check_addon(item):
        name, a, o, node = item
        res = os.path.join(out, f"{a}@{o}{node.replace('/', '-')}.dtb")
        r = run([args.fdtaddon, "-i", os.path.join(out, o + ".dtb"), "-o", res,
                 "-t", node, os.path.join(B, a + ".dtba")])
        if r.returncode:
            report(name, "ERROR", "does not apply: " + r.stderr.strip())
            return None
        return compare(name, os.path.join(out, o + ".dtb"), res)

    with concurrent.futures.ThreadPoolExecutor(args.j) as ex:
        results += [r for r in ex.map(check_addon, items) if r]

    # What each overlay adds or changes, as resources it claims.
    claims = defaultdict(lambda: defaultdict(dict))  # board -> resource -> {overlay: value}
    shown = {}  # path -> name relative to a label of the tree it lands in
    for o, before, after in results:
        board = base_of[o]
        new = [p for p in after.nodes if p not in before.nodes and not p.startswith("/__")]
        changed = [p for p in after.nodes if p in before.nodes and not p.startswith("/__")
                   and after.nodes[p] != before.nodes[p]]
        touched = set(new) | set(changed)

        for path in new:
            dis = after.disabled_ancestor(path)
            if dis and dis not in touched:
                report(o, "ERROR", f"{path} sits under disabled {after.name(dis)}, it never probes")

        for path, compat in compatibles(after, new):
            # connectors are gpio-map nexus nodes, nothing binds to them
            if (not after.enabled(path) or "simple-audio-card" in compat
                    or "gpio-map" in after.nodes[path]):
                continue
            # a fallback compatible is enough, as for the kernel's matching
            if kernel.has_bindings and not any(map(kernel.binding, compat)):
                report(o, "WARN", f'{path}: "{compat[0]}" has no binding')
            if not kernel.has_drivers:
                continue
            drivers = sorted(set().union(*map(kernel.drivers, compat)))
            if not drivers:
                report(o, "ERROR", f'{path}: no driver for {", ".join(compat)}')
            elif conf:
                syms = set().union(*map(kernel.kconfig, drivers))
                if syms and not any(conf.get(s, "n") in ("y", "m") for s in syms):
                    report(o, "WARN", f'{path}: "{compat[0]}" needs '
                           f'{" or ".join(sorted(syms))}, not enabled')

        # pins: used by a node this overlay added or changed, and by another node too
        before_users = before.pin_users()
        for pin, users in after.pin_users().items():
            mine = users & touched
            if not mine or users == before_users.get(pin):
                continue
            ctrl, n = pin
            claims[board][("pin", ctrl, n)][o] = frozenset(mine)
            shown[ctrl] = before.name(ctrl)
            others = {u for u in users - mine
                      if not any(u.startswith(m + "/") or m.startswith(u + "/") for m in mine)}
            if others:
                report(o, "ERROR", f"{after.name(ctrl)} pin {n} used by {', '.join(sorted(mine))}"
                       f" and already by {', '.join(sorted(others))}")

        # bus addresses: new children with reg on an existing bus, one device each
        for path in new:
            bus = path.rpartition("/")[0]
            if "reg" in after.nodes[path] and "@" in path and bus not in new:
                claims[board][("address", bus, path.rpartition("/")[2])][o] = \
                    after.nodes[path].get("compatible", o)
                shown[bus] = before.name(bus)

        # properties: what each overlay sets, to find two overlays setting it differently
        for path in touched:
            for prop, value in after.nodes[path].items():
                if prop in ("phandle", "status") or before.nodes.get(path, {}).get(prop) == value:
                    continue
                claims[board][("prop", path, prop)][o] = after.norm(prop, value)
                shown[path] = before.name(path)

    # Overlays that cannot go together: they set the same thing differently.
    # An overlay and the one it extends are expected to differ, so skip those.
    related = lambda a, b: a in chain(b) or b in chain(a)
    groups = defaultdict(list)  # frozenset of overlays -> [reason]
    for board, res in sorted(claims.items()):
        for (kind, where, what), by in sorted(res.items(), key=str):
            clash = {a for a in by for b in by
                     if a != b and by[a] != by[b] and not related(a, b)}
            if len(clash) > 1:
                where = shown[where]
                groups[frozenset(clash)].append(
                    f"{where} {what}" if kind == "prop" else f"{where} {kind} {what}")

    errors = 0
    names = overlays + [i[0] for i in items]
    for o in names:
        msgs = problems.get(o, [])
        errors += sum(1 for l, _ in msgs if l == "ERROR")
        print(f"{'FAIL' if any(l == 'ERROR' for l, _ in msgs) else 'ok  '} {o}")
        for level, text in msgs:
            print(f"     {level}: {text}")
    if groups:
        print("\nCannot be applied together (they use or set the same thing differently):")
        for who, why in sorted(groups.items(), key=lambda g: sorted(g[0])):
            more = f" (+{len(why) - 2} more)" if len(why) > 2 else ""
            print(f"  {', '.join(sorted(who))}\n      {'; '.join(why[:2])}{more}")
    print(f"\n{len(overlays)} overlays, {len(items)} addons on connectors, {errors} errors, "
          f"{sum(1 for m in problems.values() for l, _ in m if l == 'WARN')} warnings, "
          f"{len(groups)} conflict groups")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
