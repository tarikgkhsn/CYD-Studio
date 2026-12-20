# _halka, make ile derlenen portlar (ESP8266): mantik C'de (halka_c.c), Rust yok.
# ESP32 cmake kullanir (micropython.cmake) ve Rust kutuphanesini baglar.
HALKA_DIR := $(USERMOD_DIR)
SRC_USERMOD_C += $(HALKA_DIR)/halka.c
SRC_USERMOD_LIB_C += $(HALKA_DIR)/halka_c.c
