# Arduino device tree overlays: connector addons

This is the `addons` branch. Here the cameras are device tree addons
(`.dtsa`), not per-connector overlays. The `main` branch has the plain
overlays.

Each board has a connectors overlay that describes its camera connectors.
For each connector it exports the same symbols:
- `connector`: the connector node. Its `gpio-map` pin 1 is the camera reset.
- `conn_i2c`: the CCI I2C bus.
- `conn_csi`: the CAMSS port.
- `conn_pwr`: the camera supply.
- `conn_clk`: the camera clock.

Because both boards export the same symbols, the same camera addons apply to
the connectors of either board.

| Board | Connectors overlay | Connectors |
|---|---|---|
| UNO Q (qrb2210, "imola") | `qrb2210-arduino-imola-cameras-connectors.dtso` | `flat0`, `flat1` |
| VENTUNO Q (monaco, "monza") | `monaco-arduino-monza-cameras-connectors.dtso` | `flat0`, `flat1`, `flat2` |

- `camera-imx219-{2,4}lanes.dtsa` is one IMX219
  addon per lane configuration, for any connector of either board.
- `camera-ov5647.dtsa` is the OV5647 (Raspberry Pi camera v1), 2 lanes. Its
  module has a 25 MHz oscillator, which the driver requires, so the addon
  declares that clock itself instead of using `conn_clk`.
- `camera-imx577.dtsa` is the IMX577, 4 lanes only, because that is the only
  mode its `imx412` driver supports.
- `camera-imx296-1lane.dtsa` is the IMX296 (Raspberry Pi Global Shutter
  Camera), 1 lane, with its own 54 MHz clock like the OV5647.
- `camera-ov9281-2lanes.dtsa` is the OV9281 (Arducam global shutter),
  2 lanes.
- The VENTUNO Q connectors have no switchable camera supply, so `conn_pwr`
  there is an always-on fixed regulator.
- The VENTUNO Q connectors overlay labels the CAMSS ports itself, because
  `monaco.dtsi` doesn't label them.
- The UNO Q carrier-media and panel overlays stay overlays, because they set
  properties in existing nodes, which an addon cannot do.

| Path | Board |
|---|---|
| `overlays/unoq/` | UNO Q overlays |
| `overlays/addons/` | camera addons (`.dtsa`), for either board |
| `overlays/ventunoq/` | VENTUNO Q overlays |

## Where the sources and tools come from

- **Kernel:** branch `addons_test` of
  [SuMere/linux](https://github.com/SuMere/linux), which has the board dts
  changes for the addons. `make` makes a shallow sparse clone of it in
  `.kernel-addons/`.
- **dtc:** the in-tree dtc can't build addons or export symbols. This branch
  needs the dtc from branch `overlay-exports` of
  [SuMere/dtc](https://github.com/SuMere/dtc), which is the bootlin "dtb
  metadata and addon device-trees" RFC plus export symbols in overlays.
  `make` clones and builds it in `.dtc/`, which needs a C compiler, flex
  and bison.

## Build

```sh
make                 # everything, into build-addons/
make unoq            # UNO Q only
make ventunoq        # VENTUNO Q only
make install DESTDIR=/path/to/rootfs   # into $(DESTDIR)/boot/dtb/qcom
```

The output has:
- the base DTBs
- one `.dtbo` per overlay and one `.dtba` per addon
- `qrb2210-arduino-imola-carrier-media-full-{2,4}lanes.dtb`: the base,
  carrier-media, the 8in panel and the camera connectors, with an IMX219
  addon on both connectors
- `monaco-arduino-monza-camera.dtb`: the base and the camera connectors,
  with the IMX219 2-lane addon on `flat0`
- as on `main`, one combined DTB per other VENTUNO Q overlay (the base
  plus that overlay), except the 8in panel. These include the JHAT
  overlays, which stay overlays here: the JHAT is one connector on one
  board, so addons would not be reused.

The patched dtc writes version 18 blobs, which the kernel can't parse:
- The combined DTBs are converted to version 17.
- `make install` converts every `.dtb` to version 17.
- `.dtbo` and `.dtba` stay version 18, and only the patched
  `fdtoverlay`/`fdtaddon` can apply them.

To build a custom combination, list the base and the overlays in `DTBS`, in apply order, and the `<connector>:<addon>` pairs in `ADDON_PAIRS`. Each file is a path to a source (`.dts`, `.dtso`, `.dtsa`) or to a built file in `build-addons/`. For example, the UNO Q with the media carrier, the 8in panel, an OV5647 on `flat0` and a 2-lane IMX219 on `flat1`:

```sh
make custom NAME=media-panel-ov5647-imx219 \
    DTBS="build-addons/qrb2210-arduino-imola.dtb \
          overlays/unoq/qrb2210-arduino-imola-carrier-media.dtso \
          overlays/unoq/qrb2210-arduino-imola-carrier-media-panel-8in_touch_a-dsi.dtso \
          overlays/unoq/qrb2210-arduino-imola-cameras-connectors.dtso" \
    ADDON_PAIRS="flat0-connector:overlays/addons/camera-ov5647.dtsa \
                 flat1-connector:overlays/addons/camera-imx219-2lanes.dtsa"
```

This writes `build-addons/<NAME>.dtb` in version 17, where `NAME` defaults to `custom`. Make builds only the inputs the combination needs, and rebuilds the DTB on each run.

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
make check KERNEL_SRC=../kernel/addons-test/linux CONFIG=/path/to/.config
```

`scripts/check.py`, as on `main`, applies every overlay to its base and
every addon to every connector a connectors overlay adds, and reports:
- dtc warnings on the overlays, with the kernel's default warning set
- the dt-validate issues each one adds, if dtschema is installed
- compatibles with no binding or no driver, and drivers not enabled in
  `CONFIG`. The driver checks need a full kernel tree as `KERNEL_SRC`.
- pins or bus addresses it takes that another node already uses, and
  devices it adds under a disabled bus
- what cannot be applied together, because it uses the same pin or bus
  address or sets the same property differently

It converts every result to version 17 with the patched dtc, and reports
an error when that fails. It needs Python with pylibfdt, which dtschema
also needs. `make check` first runs `scripts/test_check.py`, a self-test on
a tiny made-up tree, with an addon case.

## Variables

| Variable | Default | |
|---|---|---|
| `KERNEL_REPO` | `https://github.com/SuMere/linux.git` | kernel repo to fetch |
| `KERNEL_REF` | `addons_test` | branch or tag to fetch |
| `KERNEL_SRC` | `.kernel-addons` | use an existing kernel tree instead, nothing is fetched |
| `DTC_REPO` | `https://github.com/SuMere/dtc.git` | dtc repo to fetch |
| `DTC_REF` | `overlay-exports` | dtc branch or tag |
| `DTC_SRC` | `.dtc` | use an already built dtc tree instead |
| `O` | `build-addons` | output directory |
| `DTBS` | | base and overlays for `make custom` |
| `ADDON_PAIRS` | | `<connector>:<addon>` pairs for `make custom` |
| `NAME` | `custom` | output name for `make custom` |

```sh
make update                        # move .kernel-addons/ to the latest KERNEL_REF
make KERNEL_SRC=../kernel/addons-test/linux DTC_SRC=../kernel/tools/dtc-bootlin
make distclean                     # remove build-addons/, .kernel-addons/ and .dtc/
```
