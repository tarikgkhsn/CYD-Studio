# Sanal laboratuvar: Arduino C++ derleyici imaji

`cyd-derle-arduino:2`: arduino-cli + ESP32 Arduino cekirdegi (4.0) + yaygin kutuphaneler, yalniz ESP32 ve
ESP32-C3 icin (diger ciplerin hazir kutuphaneleri atildi, ~2.5 GB). tr2'de kosturucu (`canli/kosturucu.py`)
her derleme icin agsiz, salt okunur, 2 GB / 2 cekirdek, 240 sn sinirli tek seferlik bir kapsayici acar.

Kurulum (nvk-build2'de, internet var):

    docker build -t cyd-derle-arduino:1 -f Dockerfile .          # asagidaki Dockerfile
    docker run --name dr-ince cyd-derle-arduino:1 bash -c "cd /opt/arduino/packages/esp32/tools && rm -rf esp32s2-libs esp32s3-libs esp32s31-libs esp32c5-libs esp32c6-libs esp32h2-libs esp32p4-libs esp32p4_es-libs"
    docker export dr-ince | docker import --change "ENV ARDUINO_DIRECTORIES_DATA=/opt/arduino" \
      --change "ENV ARDUINO_DIRECTORIES_USER=/opt/arduino/user" --change "ENV ARDUINO_DIRECTORIES_DOWNLOADS=/tmp/staging" \
      --change "WORKDIR /k" - cyd-derle-arduino:2
    # tr2'ye: ssh nvk-build2 'docker save cyd-derle-arduino:2 | gzip -1' | ssh -p 22170 cyd@tr2 'gunzip | docker load'

Notlar (olculdu, 21 Ara 2026):
- `COPY --from` ile incelten cok asamali build imaji BUYUTUR (arac zincirindeki sabit baglantilar ayri dosyaya acilir);
  export/import baglantilari korur.
- `FlashMode=dio` sart: varsayilan QIO'da emule flash QIE bitini kuramiyor, uygulama acilista assert ediyor.
- Ornek cizim ~23 sn'de derlenir; birlesik imaj (0x0'dan, 4 MB) kartta 9 sn'de acilir.
Dockerfile (`cyd-derle-arduino:1`):

```dockerfile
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
```
