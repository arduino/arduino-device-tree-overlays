# SPDX-License-Identifier: GPL-2.0
#
# Build the device trees and overlays for Arduino UNO Q (qrb2210 "imola")
# and Arduino VENTUNO Q (monaco "monza").
#
# Overlays live in overlays/<board>/. The board .dts/.dtsi, the SoC dtsi and
# the dt-bindings headers come from the Arduino kernel tree: by default a
# shallow sparse clone in .kernel/, or any tree passed as KERNEL_SRC.

KERNEL_REPO ?= https://github.com/arduino/linux-qcom.git
KERNEL_REF  ?= qcom-v7.3.1-arduino
KERNEL_SRC  ?= .kernel
O           ?= build
INSTALL_DIR ?= /boot/dtb/qcom

# make's built-in CPP is "$(CC) -E"; use plain cpp unless overridden.
ifeq ($(origin CPP),default)
CPP := cpp
endif
DTC        ?= dtc
FDTOVERLAY ?= fdtoverlay
DTC_FLAGS  ?= -@ -q

QCOM_DTS := $(KERNEL_SRC)/arch/arm64/boot/dts/qcom
CPP_FLAGS := -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
	-I $(QCOM_DTS) -I $(KERNEL_SRC)/include \
	-I $(KERNEL_SRC)/scripts/dtc/include-prefixes

# Only the default clone is fetched; a KERNEL_SRC given by the user is used as is.
ifeq ($(KERNEL_SRC),.kernel)
FETCH_STAMP := $(KERNEL_SRC)/.fetched
endif

vpath %.dtso overlays/unoq overlays/ventunoq

# UNO Q
UNOQ_BASE     := qrb2210-arduino-imola-base.dtb
UNOQ_OVERLAYS := $(patsubst %.dtso,%.dtbo,$(notdir $(wildcard overlays/unoq/*.dtso)))

qrb2210-arduino-imola-dtbs := $(UNOQ_BASE) qrb2210-arduino-imola-video_sound-usbc.dtbo
qrb2210-arduino-imola-carrier-media-full-4lanes-dtbs := $(UNOQ_BASE) \
	qrb2210-arduino-imola-carrier-media.dtbo \
	qrb2210-arduino-imola-carrier-media-camera-imx219-csi0-4lanes.dtbo \
	qrb2210-arduino-imola-carrier-media-camera-imx219-csi1-4lanes.dtbo \
	qrb2210-arduino-imola-carrier-media-panel-8in_touch_a-dsi.dtbo
qrb2210-arduino-imola-carrier-media-full-2lanes-dtbs := $(UNOQ_BASE) \
	qrb2210-arduino-imola-carrier-media.dtbo \
	qrb2210-arduino-imola-carrier-media-camera-imx219-csi0-2lanes.dtbo \
	qrb2210-arduino-imola-carrier-media-camera-imx219-csi1-2lanes.dtbo \
	qrb2210-arduino-imola-carrier-media-panel-8in_touch_a-dsi.dtbo
UNOQ_COMPOSITES := qrb2210-arduino-imola.dtb \
	qrb2210-arduino-imola-carrier-media-full-4lanes.dtb \
	qrb2210-arduino-imola-carrier-media-full-2lanes.dtb

# VENTUNO Q
VENTUNOQ_BASE     := monaco-arduino-monza.dtb
VENTUNOQ_OVERLAYS := $(patsubst %.dtso,%.dtbo,$(notdir $(wildcard overlays/ventunoq/*.dtso)))

# As in the kernel, every overlay but the csi0 cameras and the 8in panel is
# also built as a DTB of its own: the base with only that overlay.
VENTUNOQ_SINGLE := $(filter-out %-camera-csi0-imx219-2lane %-camera-csi0-imx219-4lane \
	%-carrier-panel-8in,$(VENTUNOQ_OVERLAYS:.dtbo=))
$(foreach n,$(VENTUNOQ_SINGLE),$(eval $(n)-dtbs := $(VENTUNOQ_BASE) $(n).dtbo))
VENTUNOQ_COMPOSITES := $(addsuffix .dtb,$(VENTUNOQ_SINGLE))

COMPOSITES := $(UNOQ_COMPOSITES) $(VENTUNOQ_COMPOSITES)
UNOQ       := $(addprefix $(O)/,$(UNOQ_BASE) $(UNOQ_OVERLAYS) $(UNOQ_COMPOSITES))
VENTUNOQ   := $(addprefix $(O)/,$(VENTUNOQ_BASE) $(VENTUNOQ_OVERLAYS) $(VENTUNOQ_COMPOSITES))

.PHONY: all unoq ventunoq fetch update install check clean distclean
all: unoq ventunoq
unoq: $(UNOQ)
ventunoq: $(VENTUNOQ)

fetch: $(FETCH_STAMP)

$(KERNEL_SRC)/.fetched:
	rm -rf $(KERNEL_SRC)
	git clone --depth 1 --filter=blob:none --sparse -b $(KERNEL_REF) $(KERNEL_REPO) $(KERNEL_SRC)
	git -C $(KERNEL_SRC) sparse-checkout set arch/arm64/boot/dts/qcom include/dt-bindings \
		include/uapi/linux scripts/dtc/include-prefixes
	touch $@

# Only moves the managed clone, never a tree passed as KERNEL_SRC.
update: $(FETCH_STAMP)
ifdef FETCH_STAMP
	git -C $(KERNEL_SRC) fetch --depth 1 origin $(KERNEL_REF)
	git -C $(KERNEL_SRC) checkout --detach FETCH_HEAD
else
	@echo "KERNEL_SRC=$(KERNEL_SRC) is not managed here, update it yourself"
endif

$(O):
	mkdir -p $@

# The output dir and the kernel fetch are order-only: needed, but never newer.
$(O)/%.dtb: $(QCOM_DTS)/%.dts | $(O) $(FETCH_STAMP)
	$(CPP) $(CPP_FLAGS) -MD -MT $@ -MF $(O)/$*.d -o $(O)/$*.dts.tmp $<
	$(DTC) $(DTC_FLAGS) -I dts -O dtb -o $@ $(O)/$*.dts.tmp

# Board sources appear once the kernel is fetched.
$(QCOM_DTS)/%.dts: | $(FETCH_STAMP) ;
.PRECIOUS: $(QCOM_DTS)/%.dts

$(O)/%.dtbo: %.dtso | $(O) $(FETCH_STAMP)
	$(CPP) $(CPP_FLAGS) -MD -MT $@ -MF $(O)/$*.d -o $(O)/$*.dtso.tmp $<
	$(DTC) $(DTC_FLAGS) -I dts -O dtb -o $@ $(O)/$*.dtso.tmp

# Composite DTBs: the base with overlays applied, as the kernel's <name>-dtbs.
.SECONDEXPANSION:
$(addprefix $(O)/,$(COMPOSITES)): $(O)/%.dtb: $$(addprefix $(O)/,$$($$*-dtbs))
	$(FDTOVERLAY) -i $< -o $@ $(filter-out $<,$^)

install: all
	install -d $(DESTDIR)$(INSTALL_DIR)
	install -m 0644 $(UNOQ) $(VENTUNOQ) $(DESTDIR)$(INSTALL_DIR)/

# Validate the overlays and look for weak points, see scripts/check.py. The
# managed clone gets the bindings for the schema check; the driver checks
# need a full tree as KERNEL_SRC. CONFIG lists .config files to check against.
check: all
ifdef FETCH_STAMP
	git -C $(KERNEL_SRC) sparse-checkout add Documentation/devicetree/bindings
endif
	python3 scripts/test_check.py
	python3 scripts/check.py --build $(O) --kernel $(KERNEL_SRC) $(addprefix --config ,$(CONFIG))

clean:
	rm -rf $(O)

distclean: clean
	rm -rf .kernel

-include $(wildcard $(O)/*.d)
