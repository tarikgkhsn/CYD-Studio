#!/bin/sh
# nvk-build2'de calisir (Docker imaji cyd-rust-esp:1, bkz. rust/Dockerfile):
#   docker run --rm -v $PWD:/work cyd-rust-esp:1 sh derle.sh
# 1) testler (bilgisayarda)  2) ESP32 (Xtensa) icin statik kutuphane
# 3) yalniz kullanilan kod tek nesneye: cmod/halka/libcyd_halka.a olarak kopyalanir
set -e
export PATH=/usr/local/cargo/bin:$PATH
. /root/export-esp.sh
cargo +stable test 2>&1 | grep -E "^test |test result" | grep -v "0 passed"
cargo +esp build --release --target xtensa-esp32-none-elf -Zbuild-std=core 2>&1 | tail -1
G=$(mktemp -d)
cd $G
xtensa-esp32-elf-ar x /work/target/xtensa-esp32-none-elf/release/libcyd_halka.a
D=$(for s in halka_ac halka_ekle halka_gez halka_durum halka_temizle halka_sira_ata; do printf -- '-u %s ' $s; done)
xtensa-esp32-elf-ld -r --gc-sections $D -o tek.o *.o
xtensa-esp32-elf-strip --strip-debug tek.o
xtensa-esp32-elf-objcopy --strip-unneeded $(echo $D | sed 's/-u/-K/g') tek.o ince.o
rm -f /work/libcyd_halka.a
xtensa-esp32-elf-ar rcs /work/libcyd_halka.a ince.o
xtensa-esp32-elf-size ince.o | tail -1
ls -l /work/libcyd_halka.a
