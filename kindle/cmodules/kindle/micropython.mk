# MicroPython の USER_C_MODULES から読まれる。
#   FBINK_DIR: ビルド済みの FBInk（Release/libfbink.a と fbink.h）の場所
#   M5GFX_DIR: M5GFX の checkout（src/ を使う）
#   JPEG_DIR: ビルド済みの libjpeg-turbo（include/ と lib/libjpeg.a）
KINDLE_MOD_DIR := $(USERMOD_DIR)

SRC_USERMOD_C += $(KINDLE_MOD_DIR)/modkindle.c
SRC_USERMOD_CXX += $(KINDLE_MOD_DIR)/lcd.cpp

# M5GFX は描画（スプライト）・字体（efont 日本語）・画像の展開だけを使う。画面への出力は FBInk。
M5GFX_SRC := $(M5GFX_DIR)/src
SRC_USERMOD_LIB_CXX += $(wildcard $(M5GFX_SRC)/lgfx/v1/*.cpp) \
	$(wildcard $(M5GFX_SRC)/lgfx/v1/misc/*.cpp) \
	$(wildcard $(M5GFX_SRC)/lgfx/v1/platforms/framebuffer/*.cpp)
SRC_USERMOD_LIB_C += $(wildcard $(M5GFX_SRC)/lgfx/utility/*.c) \
	$(M5GFX_SRC)/lgfx/Fonts/efont/lgfx_efont_ja.c

CFLAGS_USERMOD += -I$(FBINK_DIR) -I$(JPEG_DIR)/include -I$(M5GFX_SRC) -DLGFX_LINUX_FB -Wno-error -ffunction-sections -fdata-sections
CXXFLAGS_USERMOD += -I$(FBINK_DIR) -I$(JPEG_DIR)/include -I$(M5GFX_SRC) -DLGFX_LINUX_FB -Wno-error -std=gnu++17 -fno-exceptions -fno-rtti -ffunction-sections -fdata-sections
LDFLAGS_USERMOD += $(FBINK_DIR)/Release/libfbink.a $(JPEG_DIR)/lib/libjpeg.a -lstdc++ -lm -lpthread -Wl,--gc-sections
