# MicroPython の USER_C_MODULES から読まれる。FBINK_DIR に、ビルド済みの FBInk（libfbink.a と fbink.h）の場所を渡す。
KINDLE_MOD_DIR := $(USERMOD_DIR)

SRC_USERMOD += $(KINDLE_MOD_DIR)/modkindle.c
CFLAGS_USERMOD += -I$(FBINK_DIR)
LDFLAGS_USERMOD += $(FBINK_DIR)/Release/libfbink.a -lm
