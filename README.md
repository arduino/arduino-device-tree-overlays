# Arduino device tree overlays

Device tree overlays for the Arduino UNO Q (qrb2210, "imola") and the
Arduino VENTUNO Q (monaco, "monza"), and a Makefile that builds them with
the board DTBs.

| Path | Board |
|---|---|
| `overlays/unoq/` | UNO Q (`qrb2210-arduino-imola-*`) |
| `overlays/ventunoq/` | VENTUNO Q (`monaco-arduino-monza-*`) |

Only the overlays live here. The board `.dts`/`.dtsi`, the SoC dtsi and the
dt-bindings headers come from the Arduino kernel,
[arduino/linux-qcom](https://github.com/arduino/linux-qcom). On the first
build, `make` makes a shallow sparse clone of it in `.kernel/` (about 50 MB).

Connector/addon test overlays live on a separate branch.

## Build

Needs `git`, `cpp`, `dtc` and `fdtoverlay` (from dtc).

```sh
make                 # everything, into build/
make unoq            # UNO Q only
make ventunoq        # VENTUNO Q only
make install DESTDIR=/path/to/rootfs   # into $(DESTDIR)/boot/dtb/qcom
```

The output has:
- the base DTBs: `qrb2210-arduino-imola-base.dtb` and `monaco-arduino-monza.dtb`
- one `.dtbo` per overlay
- the combined DTBs the kernel also builds, such as
  `qrb2210-arduino-imola.dtb` (base + `video_sound-usbc`) and
  `qrb2210-arduino-imola-carrier-media-full-{2,4}lanes.dtb`
- for VENTUNO Q, one combined DTB per overlay (the base plus that overlay),
  except the csi0 IMX219 and 8in panel overlays

The VENTUNO Q JHAT overlays (audio HATs, I2C and SPI devices, GPIO
utilities) come from
[monaco-overlays](https://github.com/Srinivas-Kandagatla/monaco-overlays).

Applying the overlays at build time also checks that they still match the
fetched board dts.

## Kernel config

`configs/jhat.config` enables the drivers for the VENTUNO Q JHAT overlays.
Merge it on top of the board config:

```sh
scripts/kconfig/merge_config.sh -m .config /path/to/configs/jhat.config
make olddefconfig
```

## Check

```sh
make check                                    # schema and conflicts
make check KERNEL_SRC=../kernel/linux CONFIG=../kernel/linux/.config
```

`scripts/check.py` applies every overlay to its base and reports:
- dtc warnings with the kernel's default warning set
- the dt-validate issues the overlay adds, if dtschema is installed
- compatibles with no binding or no driver, and drivers not enabled in
  `CONFIG`. The driver checks need a full kernel tree as `KERNEL_SRC`.
- pins or bus addresses it takes that another node already uses, and
  devices it adds under a disabled bus
- the overlays that cannot be applied together, because they use the same
  pin or bus address or set the same property differently

It needs Python with pylibfdt, which dtschema also needs. It exits non-zero
on errors: an overlay that does not apply, a pin or address clash, or a
device with no driver. `make check` first runs `scripts/test_check.py`, a
self-test on a tiny made-up tree.

## Kernel source

| Variable | Default | |
|---|---|---|
| `KERNEL_REPO` | `https://github.com/arduino/linux-qcom.git` | repo to fetch |
| `KERNEL_REF` | `qcom-v7.3.1-arduino` | branch or tag to fetch |
| `KERNEL_SRC` | `.kernel` | use an existing kernel tree instead, nothing is fetched |
| `O` | `build` | output directory |

```sh
make update                        # move .kernel/ to the latest KERNEL_REF
make KERNEL_SRC=../kernel/linux    # build against a local tree
make distclean                     # remove build/ and .kernel/
```
