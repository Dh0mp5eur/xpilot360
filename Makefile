# Greffon et tests sur PC. Rien ici ne contacte la console.
#   make          build/xpilot360.xex, controle
#   make test     tous les tests sur PC
#   make origine  la copie de xSDK est-elle identique a l'original ?

# Chemins propres a chaque PC : dans local.mk, hors de Git. TOOLCHAIN : prefixe du compilateur de xSDK.
-include local.mk
TOOLCHAIN ?= powerpc-xsdk-elf-
XSDK_ORIGINE ?= ../xsdk
CC := $(TOOLCHAIN)gcc
OBJDUMP := $(TOOLCHAIN)objdump
AR := $(TOOLCHAIN)ar
PPC_LINUX_CC ?= powerpc-linux-gnu-gcc
PYTHON ?= python3
export PYTHONDONTWRITEBYTECODE := 1

B := build
BASE := 0x91440000
# Fin de la zone libre (xsdk : docs/GUIDE.md, « Plugins »).
FIN := 0x91680000
WARNINGS := -Wall -Wextra -Werror
# Les options de xSDK pour les greffons (Makefile, PLUGIN_CFLAGS).
CFLAGS := -mcpu=cell -fno-pic -std=gnu17 -O2 -g $(WARNINGS) -Ixsdk/include -Igreffon -MMD -MP \
	-msoft-float -mno-altivec -fno-tree-loop-distribute-patterns

IMPORTS := $(shell $(PYTHON) xsdk/tools/gen_imports.py --list xsdk/imports/imports.txt)

.PHONY: all test test-greffon test-pc test-images test-horloge test-xex test-noyau controle origine clean
.DELETE_ON_ERROR:
.SECONDARY:
all: controle

$(B)/imports/fait: xsdk/imports/imports.txt xsdk/tools/gen_imports.py
	$(PYTHON) xsdk/tools/gen_imports.py $< $(@D)
	@touch $@
$(IMPORTS:%=$(B)/imports/%.S): $(B)/imports/fait ;
$(B)/imports/%.o: $(B)/imports/%.S
	@$(CC) -mcpu=cell -Wa,-mregnames -c $< -o $@

$(B)/%.o: greffon/%.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@
$(B)/xsdk/%.o: xsdk/src/%.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/libxsdk_plugin.a: $(B)/xsdk/plugin.o $(IMPORTS:%=$(B)/imports/%.o)
	@rm -f $@
	@$(AR) rcs $@ $^

OBJETS := $(B)/xpilot.o $(B)/mesure.o $(B)/manette.o $(B)/capture.o $(B)/journal.o

$(B)/xpilot360.elf: $(OBJETS) $(B)/libxsdk_plugin.a xsdk/src/xsdk_plugin.ld
	$(CC) -static -nostdlib -T xsdk/src/xsdk_plugin.ld -Wl,--defsym=xsdk_plugin_base=$(BASE) -Wl,-Map,$(B)/xpilot360.map \
		$(OBJETS) $(B)/libxsdk_plugin.a -o $@

$(B)/xpilot360.xex: $(B)/xpilot360.elf xsdk/tools/elf2xex.py
	$(PYTHON) xsdk/tools/elf2xex.py --dll $(BASE) $< $@

controle: $(B)/xpilot360.xex
	$(OBJDUMP) -d $(B)/xpilot360.elf > $(B)/xpilot360.dis
	$(PYTHON) xsdk/tools/check_plugin.py < $(B)/xpilot360.dis
	$(PYTHON) outils/verifier_xex.py $(B)/xpilot360.xex $(B)/xpilot360.elf --base $(BASE) --fin $(FIN)

# Le meme code du greffon et le meme plugin.c, en PowerPC sous qemu, avec un faux noyau et un faux XBDM.
$(B)/tests/guest: tests/guest.c greffon/xpilot.c greffon/mesure.c greffon/manette.c greffon/capture.c greffon/journal.c $(wildcard greffon/*.h) xsdk/src/plugin.c xsdk/include/xsdk/kernel.h xsdk/include/xsdk/plugin.h
	@mkdir -p $(@D)
	$(PPC_LINUX_CC) -static -std=gnu17 -O2 $(WARNINGS) -DXPILOT_TEST -Ixsdk/include -Igreffon -o $@ $(filter %.c,$^) -pthread

# Cinq parties independantes, lancees en meme temps.
test:
	@$(MAKE) --no-print-directory -j5 -Otarget test-greffon test-pc test-images test-xex test-noyau
	@$(MAKE) --no-print-directory test-horloge
test-greffon: $(B)/tests/guest
	timeout 100 $(PYTHON) tests/test_greffon.py $<
test-pc: $(B)/tests/guest $(B)/xpilot360.xex
	timeout 100 $(PYTHON) tests/test_xpilot.py $<
test-images: $(B)/tests/guest $(B)/xpilot360.xex
	timeout 100 $(PYTHON) tests/test_xpilot.py $< images
test-horloge: $(B)/tests/guest
	timeout 60 $(PYTHON) tests/test_xpilot.py $< horloge
test-xex: controle
	timeout 100 $(PYTHON) tests/test_xex.py $(B)/xpilot360.xex $(B)/xpilot360.elf $(BASE) $(FIN)
test-noyau:
	timeout 100 $(PYTHON) tests/test_noyau.py $(OBJDUMP)
	timeout 100 $(PYTHON) tests/test_manette.py

# Instructions de Microsoft, jamais publiees : chacun les tire de sa propre console (README.md).
greffon/noyau17559.h:
	@echo "greffon/noyau17559.h manque : le fabriquer avec outils/entete_noyau.py (voir README.md)"; exit 1

origine:
	@for f in LICENSE src/plugin.c src/xsdk_plugin.ld include/xsdk/kernel.h include/xsdk/plugin.h imports/imports.txt \
		tools/gen_imports.py tools/elf2xex.py tools/check_plugin.py; do cmp xsdk/$$f $(XSDK_ORIGINE)/$$f || exit 1; done
	@echo "copie de xSDK identique a l'original"

clean:
	rm -rf $(B)

-include $(wildcard $(B)/*.d $(B)/xsdk/*.d)
