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

## ESP-IDF C (`idf/`, imaj `cyd-derle-idf:3`)

Sablon proje (`idf/sablon`) ESP32 ve ESP32-C3 icin imaj kurulurken derlenir; kullanicinin `main.c`'si
yalniz artimli derlenir (~13 sn). `derle.sh <esp32|esp32c3>`: `/k/main.c` -> `/cikti/sanal.merged.bin`.

    docker build -t cyd-derle-idf:1 .                               # idf/ klasorunde
    docker run --name idf-ince cyd-derle-idf:1 bash -c "echo v5.5.1 > /opt/esp/idf/version.txt && \
      rm -rf /opt/esp/idf/.git /opt/esp/idf/docs /opt/esp/idf/examples /opt/esp/dist /root/.cache /var/lib/apt/lists/*"
    docker export idf-ince | docker import --change "ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
      --change "ENV IDF_PATH=/opt/esp/idf" --change "ENV IDF_TOOLS_PATH=/opt/esp" --change "ENV IDF_PYTHON_CHECK_CONSTRAINTS=no" \
      --change "ENV IDF_CCACHE_ENABLE=0" - cyd-derle-idf:2
    # .git gidince IDF surum etiketi degisir ve sablonun tamami yeniden derlenir (2 dk): sablonu inceltilmis imajda bir kez daha derle
    docker run --name idf-sab --tmpfs /w:size=3g,exec cyd-derle-idf:2 bash -c '. /opt/esp/idf/export.sh; for c in esp32 esp32c3; do \
      cp -a /opt/sablon/$c /w/$c && cd /w/$c && idf.py build && rm -rf /opt/sablon/$c && cp -a /w/$c /opt/sablon/$c && chmod -R a+rwX /opt/sablon/$c; done'
    docker commit idf-sab cyd-derle-idf:3

- gdb/openocd/ulp araclari silinmez: `export.sh` eksik araci hata sayar.
- Sablon `/w/<cip>` yolunda derlenir (CMake mutlak yolu kaydeder); kosarken `/w` tmpfs.

## Rust (`rust/`, imaj `cyd-derle-rust:4`)

esp-generate 2.0 sablonu (esp-hal 1.2, no_std) + esp-println (UART). `ornek.rs` imaj kurulurken derlenir
(bagimliliklar hazir); kullanicinin `main.rs`'i `--offline` ~2 sn'de derlenir.

    docker build -t cyd-derle-rust:1 .                              # rust/ klasorunde, FROM cyd-rust-esp:1
    T=/usr/local/rustup/toolchains
    docker run --name rs-ince cyd-derle-rust:1 bash -c "rm -rf $T/esp/xtensa-esp32-elf-clang $T/esp/share $T/stable-*/share \
      $T/1.*/share; sed -i /LIBCLANG/d /opt/export-esp.sh"
    docker export rs-ince | docker import --change "ENV PATH=/usr/local/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
      --change "ENV RUSTUP_HOME=/usr/local/rustup" --change "ENV CARGO_HOME=/usr/local/cargo" - cyd-derle-rust:4

- ESP32 (Xtensa) ve ESP32-C3. ESP32'de `yama_lx_rt.py` sart: xtensa-lx-rt 0.23.0 `Reset`'i uc ayri `global_asm!`
  blogunda yazip arka arkaya dizileceklerini varsayiyor, rustc 1.100 (esp) sirayi degistiriyor; program
  `main`'e hic ulasmiyor (23 Ara 2026; kod gercek kartta da ayni). Yeni surumde duzelirse yama "uymadi" der, kaldirilir.
- 23 Ara 2026'da yayinlanan `:4`, bu Dockerfile'in ilk halinden uretilen `:1`'in ustune ayni yama uygulanarak yapildi.
- `ESP_HAL_CONFIG_MIN_CHIP_REVISION = "0"`: emulator v0.0 bildirir, esp-hal'in ESP32 varsayilani v3.0.
- `cargo registry/cache` silinmez: build-std (core) `--offline` icin .crate dosyalarini ister.

## Kosturucu ile

`kosturucu.py` `DILLER`: kapsayici `--user`, `--network none`, `--cap-drop=ALL`, `no-new-privileges`,
`--pids-limit=512`, `/tmp` ve `/w` boyutlu tmpfs (`/w` mode=1777: kosturucu root degil), `--rm`; Arduino ve IDF ayrica `--read-only`
(cargo `CARGO_HOME`'a kilit yazar).
