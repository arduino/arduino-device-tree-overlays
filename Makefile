# SPDX-License-Identifier: GPL-2.0
#
# Build the device trees and overlays for Arduino UNO Q (qrb2210 "imola")
# and Arduino VENTUNO Q (monaco "monza").
#
# addons branch: the cameras are addons (.dtsa) applied to the camera
# connectors exported by each board's *-cameras-connectors.dtso.
#
# Overlays live in overlays/<board>/, addons in overlays/addons/. The board .dts/.dtsi, the SoC
# dtsi and the dt-bindings headers come from the kernel tree with the addon
# changes: by default a shallow sparse clone in .kernel-addons/, or any tree passed
# as KERNEL_SRC.
#
# Addons and export symbols need dtc from the overlay-exports branch of
# SuMere/dtc (the bootlin addon RFC plus overlay export symbols): by default
# cloned and built in .dtc/, or any built dtc tree passed as DTC_SRC.

KERNEL_REPO ?= https://github.com/SuMere/linux.git
KERNEL_REF  ?= addons_test
DTC_REPO    ?= https://github.com/SuMere/dtc.git
DTC_REF     ?= overlay-exports
DTC_SRC     ?= .dtc
KERNEL_SRC  ?= .kernel-addons
O           ?= build-addons
INSTALL_DIR ?= /boot/dtb/qcom

# make's built-in CPP is "$(CC) -E"; use plain cpp unless overridden.
# The macOS cpp is a cc wrapper that misparses these flags, so keep cc -E there.
ifeq ($(origin CPP),default)
CPP := $(if $(filter Darwin,$(shell uname -s)),$(CC) -E,cpp)
endif
DTC        ?= $(DTC_SRC)/dtc
FDTOVERLAY ?= $(DTC_SRC)/fdtoverlay
FDTADDON   ?= $(DTC_SRC)/fdtaddon
DTC_FLAGS  ?= -@ -q

QCOM_DTS := $(KERNEL_SRC)/arch/arm64/boot/dts/qcom
CPP_FLAGS := -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
	-I $(QCOM_DTS) -I $(KERNEL_SRC)/include \
	-I $(KERNEL_SRC)/scripts/dtc/include-prefixes

# Only the default clone is fetched; a KERNEL_SRC given by the user is used as is.
ifeq ($(KERNEL_SRC),.kernel-addons)
FETCH_STAMP := $(KERNEL_SRC)/.fetched
endif
ifeq ($(DTC_SRC),.dtc)
DTC_STAMP := $(DTC_SRC)/.built
endif

vpath %.dtso overlays/unoq overlays/ventunoq
vpath %.dtsa overlays/addons

# The camera addons only use the connector exports, so they apply to the
# connectors of both boards.
ADDONS := $(patsubst %.dtsa,%.dtba,$(notdir $(wildcard overlays/addons/*.dtsa)))

# UNO Q
UNOQ_BASE     := qrb2210-arduino-imola.dtb
UNOQ_OVERLAYS := $(patsubst %.dtso,%.dtbo,$(notdir $(wildcard overlays/unoq/*.dtso)))

# <name>-addons lists <connector node>:<addon> pairs, applied after the overlays.
qrb2210-arduino-imola-carrier-media-full-4lanes-dtbs := $(UNOQ_BASE) \
	qrb2210-arduino-imola-carrier-media.dtbo \
	qrb2210-arduino-imola-carrier-media-panel-8in_touch_a-dsi.dtbo \
	qrb2210-arduino-imola-cameras-connectors.dtbo
qrb2210-arduino-imola-carrier-media-full-4lanes-addons := \
	flat0-connector:camera-imx219-4lanes.dtba \
	flat1-connector:camera-imx219-4lanes.dtba
qrb2210-arduino-imola-carrier-media-full-2lanes-dtbs := $(UNOQ_BASE) \
	qrb2210-arduino-imola-carrier-media.dtbo \
	qrb2210-arduino-imola-carrier-media-panel-8in_touch_a-dsi.dtbo \
	qrb2210-arduino-imola-cameras-connectors.dtbo
qrb2210-arduino-imola-carrier-media-full-2lanes-addons := \
	flat0-connector:camera-imx219-2lanes.dtba \
	flat1-connector:camera-imx219-2lanes.dtba
UNOQ_COMPOSITES := qrb2210-arduino-imola-carrier-media-full-4lanes.dtb \
	qrb2210-arduino-imola-carrier-media-full-2lanes.dtb

# VENTUNO Q
VENTUNOQ_BASE     := monaco-arduino-monza.dtb
VENTUNOQ_OVERLAYS := $(patsubst %.dtso,%.dtbo,$(notdir $(wildcard overlays/ventunoq/*.dtso)))

monaco-arduino-monza-camera-dtbs := $(VENTUNOQ_BASE) \
	monaco-arduino-monza-cameras-connectors.dtbo
monaco-arduino-monza-camera-addons := \
	flat0-connector:camera-imx219-2lanes.dtba
# As on main, every other overlay but the 8in panel is also built as a DTB
# of its own: the base with only that overlay.
VENTUNOQ_SINGLE := $(filter-out %-cameras-connectors %-carrier-panel-8in,$(VENTUNOQ_OVERLAYS:.dtbo=))
$(foreach n,$(VENTUNOQ_SINGLE),$(eval $(n)-dtbs := $(VENTUNOQ_BASE) $(n).dtbo))
VENTUNOQ_COMPOSITES := monaco-arduino-monza-camera.dtb $(addsuffix .dtb,$(VENTUNOQ_SINGLE))

# make custom NAME=<name> DTBS="<base> <overlay>..." ADDON_PAIRS="<connector>:<addon>..."
# builds $(O)/<name>.dtb, always again; each file is a source or built path.
NAME ?= custom
# Lists pasted over several lines arrive with newlines, which make does not split on.
define nl


endef
$(NAME)-dtbs   := $(patsubst %.dts,%.dtb,$(patsubst %.dtso,%.dtbo,$(notdir $(subst $(nl), ,$(DTBS)))))
$(NAME)-addons := $(foreach a,$(subst $(nl), ,$(ADDON_PAIRS)),$(firstword $(subst :, ,$(a))):$(patsubst \
	%.dtsa,%.dtba,$(notdir $(lastword $(subst :, ,$(a))))))

COMPOSITES := $(UNOQ_COMPOSITES) $(VENTUNOQ_COMPOSITES) $(if $(DTBS),$(NAME).dtb)
UNOQ       := $(addprefix $(O)/,$(UNOQ_BASE) $(UNOQ_OVERLAYS) $(ADDONS) $(UNOQ_COMPOSITES))
VENTUNOQ   := $(addprefix $(O)/,$(VENTUNOQ_BASE) $(VENTUNOQ_OVERLAYS) $(ADDONS) $(VENTUNOQ_COMPOSITES))

.PHONY: all unoq ventunoq custom $(O)/$(NAME).dtb fetch update install check clean distclean
all: unoq ventunoq
unoq: $(UNOQ)
ventunoq: $(VENTUNOQ)
custom: $(O)/$(NAME).dtb
ifneq ($(filter custom,$(MAKECMDGOALS)),)
ifndef DTBS
$(error custom needs DTBS, see the Makefile)
endif
endif

fetch: $(FETCH_STAMP) $(DTC_STAMP)

$(KERNEL_SRC)/.fetched:
	rm -rf $(KERNEL_SRC)
	git clone --depth 1 --filter=blob:none --sparse -b $(KERNEL_REF) $(KERNEL_REPO) $(KERNEL_SRC)
	git -C $(KERNEL_SRC) sparse-checkout set arch/arm64/boot/dts/qcom include/dt-bindings \
		include/uapi/linux scripts/dtc/include-prefixes
	touch $@

# The fork builds with -Werror, which newer compilers break on, and its
# Makefile does not list the fdtaddon objects. The tools link libfdt.a, so
# they do not pick up a system libfdt that cannot read version 18 blobs.
$(DTC_SRC)/.built:
	rm -rf $(DTC_SRC)
	git clone --depth 1 -b $(DTC_REF) $(DTC_REPO) $(DTC_SRC)
	$(MAKE) -C $(DTC_SRC) NO_PYTHON=1 NO_YAML=1 LIBFDT_dep=libfdt/libfdt.a EXTRA_CFLAGS=-Wno-error \
		FDTADDON_OBJS="fdtaddon.o util.o" dtc fdtoverlay fdtaddon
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

# The output dir, the kernel fetch and the dtc build are order-only: needed,
# but never newer.
$(O)/%.dtb: $(QCOM_DTS)/%.dts | $(O) $(FETCH_STAMP) $(DTC_STAMP)
	$(CPP) $(CPP_FLAGS) -MD -MT $@ -MF $(O)/$*.d -o $(O)/$*.dts.tmp $<
	$(DTC) $(DTC_FLAGS) -I dts -O dtb -o $@ $(O)/$*.dts.tmp

# Board sources appear once the kernel is fetched.
$(QCOM_DTS)/%.dts: | $(FETCH_STAMP) ;
.PRECIOUS: $(QCOM_DTS)/%.dts

$(O)/%.dtbo: %.dtso | $(O) $(FETCH_STAMP) $(DTC_STAMP)
	$(CPP) $(CPP_FLAGS) -MD -MT $@ -MF $(O)/$*.d -o $(O)/$*.dtso.tmp $<
	$(DTC) $(DTC_FLAGS) -I dts -O dtb -o $@ $(O)/$*.dtso.tmp

# Addons have no root node, so no -@.
$(O)/%.dtba: %.dtsa | $(O) $(FETCH_STAMP) $(DTC_STAMP)
	$(CPP) $(CPP_FLAGS) -MD -MT $@ -MF $(O)/$*.d -o $(O)/$*.dtsa.tmp $<
	$(DTC) -q -I dts -O dtb -o $@ $(O)/$*.dtsa.tmp

# Composite DTBs: the base with the <name>-dtbs overlays, then the
# <name>-addons. The patched dtc writes version 18 blobs, which the kernel
# cannot parse, so the result is converted to version 17.
.SECONDEXPANSION:
$(addprefix $(O)/,$(COMPOSITES)): $(O)/%.dtb: $$(addprefix $(O)/,$$($$*-dtbs)) \
		$$(addprefix $(O)/,$$(foreach a,$$($$*-addons),$$(lastword $$(subst :, ,$$(a)))))
	$(FDTOVERLAY) -i $< -o $@.tmp $(filter %.dtbo,$^)
	for a in $($*-addons); do \
		$(FDTADDON) -i $@.tmp -o $@.tmp2 -t /$${a%%:*} $(O)/$${a#*:} && mv $@.tmp2 $@.tmp || exit; \
	done
	$(DTC) -q -I dtb -O dtb -V 17 -o $@ $@.tmp
	rm $@.tmp

# DTBs are installed as version 17 so the kernel can boot them; overlays and
# addons stay version 18, only the patched fdtoverlay/fdtaddon apply them.
install: all
	install -d $(DESTDIR)$(INSTALL_DIR)
	install -m 0644 $(filter-out %.dtb,$(sort $(UNOQ) $(VENTUNOQ))) $(DESTDIR)$(INSTALL_DIR)/
	for f in $(filter %.dtb,$(UNOQ) $(VENTUNOQ)); do \
		$(DTC) -q -I dtb -O dtb -V 17 -o $(DESTDIR)$(INSTALL_DIR)/$${f##*/} $$f || exit; \
	done

# Validate the overlays and addons and look for weak points, see
# scripts/check.py. The managed clone gets the bindings for the schema check;
# the driver checks need a full tree as KERNEL_SRC. CONFIG lists .config
# files to check against.
check: all
ifdef FETCH_STAMP
	git -C $(KERNEL_SRC) sparse-checkout add Documentation/devicetree/bindings
endif
	DTC=$(DTC) FDTOVERLAY=$(FDTOVERLAY) FDTADDON=$(FDTADDON) python3 scripts/test_check.py
	python3 scripts/check.py --build $(O) --kernel $(KERNEL_SRC) --dtc $(DTC) \
		--fdtoverlay $(FDTOVERLAY) --fdtaddon $(FDTADDON) $(addprefix --config ,$(CONFIG))

clean:
	rm -rf $(O)

distclean: clean
	rm -rf .kernel-addons .dtc

-include $(wildcard $(O)/*.d)
