#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Self-test for check.py: a tiny base and overlays with known problems.

DTC, FDTOVERLAY and FDTADDON pick the tools; with FDTADDON, the patched dtc
from the addons branch, it also checks two addons on a connector.
"""

import os
import subprocess
import sys
import tempfile

DTC = os.environ.get("DTC", "dtc")
FDTADDON = os.environ.get("FDTADDON")

BASE = """/dts-v1/;
/ {
	#address-cells = <1>; #size-cells = <1>;
	tlmm: pinctrl { gpio-controller; #gpio-cells = <2>; };
	led { compatible = "gpio-leds"; gpios = <&tlmm 5 0>; };
	i2c0: i2c@1000 { reg = <0x1000 0x100>; #address-cells = <1>; #size-cells = <0>; };
	i2c1: i2c@2000 { reg = <0x2000 0x100>; #address-cells = <1>; #size-cells = <0>;
		status = "disabled"; };
};
"""

OVERLAYS = {
    # a and b take the same pin and address: they cannot go together
    "a": "&{/} { fan-a { gpios = <&tlmm 7 0>; }; }; &i2c0 { dev@10 { reg = <0x10>; }; };",
    "b": "&{/} { fan-b { gpios = <&tlmm 7 0>; }; }; &i2c0 { dev@10 { reg = <0x10>; }; };",
    # c takes a pin the base already uses
    "c": "&{/} { key { gpios = <&tlmm 5 0>; }; };",
    # d adds a device under a disabled bus
    "d": "&i2c1 { dev@20 { reg = <0x20>; }; };",
}


# x and y put different devices at the same address of the connector's bus
CONNECTOR = """&{/} {
	flat0_conn: flat0-connector {
		compatible = "test,conn";
		#gpio-cells = <2>;
		gpio-map-mask = <0xf 0x0>;
		gpio-map-pass-thru = <0x0 0xf>;
		gpio-map = <1 0 &tlmm 9 0>;
		/export/ connector: &flat0_conn;
		/export/ conn_i2c: &i2c0;
	};
};"""
ADDONS = {
    "x": '&connector.conn_i2c { dev@30 { compatible = "test,x"; reg = <0x30>; }; };',
    "y": '&connector.conn_i2c { dev@30 { compatible = "test,y"; reg = <0x30>; }; };',
}


def dtc(src, out, *flags):
    subprocess.run([DTC, "-q", *flags, "-I", "dts", "-O", "dtb", "-o", out, "-"],
                   input=src, text=True, check=True)


with tempfile.TemporaryDirectory() as d:
    dtc(BASE, os.path.join(d, "monaco-arduino-monza.dtb"), "-@")
    for name, body in OVERLAYS.items():
        dtc("/dts-v1/;\n/plugin/;\n" + body,
            os.path.join(d, f"monaco-arduino-monza-{name}.dtbo"), "-@")
    tools = ["--dtc", DTC, "--fdtoverlay", os.environ.get("FDTOVERLAY", "fdtoverlay")]
    if FDTADDON:
        dtc("/dts-v1/;\n/plugin/;\n" + CONNECTOR,
            os.path.join(d, "monaco-arduino-monza-conn.dtbo"), "-@")
        for name, body in ADDONS.items():
            dtc('/dts-v1/;\n/addon/;\n/import/ connector: "test,conn";\n' + body,
                os.path.join(d, f"{name}.dtba"))
        tools += ["--fdtaddon", FDTADDON]
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "check.py"),
                        "--build", d, "--kernel", os.path.join(d, "none"), "--no-schema", *tools],
                       capture_output=True, text=True)

out = r.stdout.replace("monaco-arduino-monza-", "")
expect = [
    "FAIL c", "&tlmm pin 5 used by /key and already by /led",
    "FAIL d", "/i2c@2000/dev@20 sits under disabled &i2c1",
    "ok   a", "ok   b", "  a, b\n", "&tlmm pin 7", "&i2c0 address dev@10",
]
if FDTADDON:
    expect += ["ok   x on conn/flat0-connector", "ok   y on conn/flat0-connector",
               "  x on conn/flat0-connector, y on conn/flat0-connector\n"]
missing = [e for e in expect if e not in out]
assert r.returncode == 1 and not missing, f"exit {r.returncode}, missing {missing}:\n{out}"
assert "c, " not in out and ", c" not in out, "c conflicts with nothing:\n" + out
print("check.py self-test ok" + (", with addons" if FDTADDON else ""))
