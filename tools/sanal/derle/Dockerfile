# CYD Studio sanal laboratuvar: Arduino C++ derleyici (tek seferlik, agsiz kapsayicida calisir)
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl python3 python3-serial && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | BINDIR=/usr/local/bin sh
ENV ARDUINO_DIRECTORIES_DATA=/opt/arduino ARDUINO_DIRECTORIES_USER=/opt/arduino/user ARDUINO_DIRECTORIES_DOWNLOADS=/opt/arduino/staging
RUN arduino-cli config init && arduino-cli config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json \
 && arduino-cli core update-index && arduino-cli core install esp32:esp32
RUN arduino-cli lib install "Adafruit NeoPixel" "Adafruit SSD1306" "Adafruit GFX Library" "LiquidCrystal I2C" "ESP32Servo" "Adafruit BMP280 Library" "Adafruit AHTX0" "Adafruit SHT31 Library" "BH1750" "MPU6050" "RTClib" "TFT_eSPI" \
 && rm -rf /opt/arduino/staging
# derleme: /k/sketch/sketch.ino -> /cikti/sketch.ino.merged.bin
WORKDIR /k
