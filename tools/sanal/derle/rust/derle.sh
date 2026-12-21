#!/bin/bash
# Kapsayicida: /k/main.rs -> /cikti/sanal.merged.bin. Hedef: $1 (esp32 | esp32c3).
# Onceden derlenmis sablon /opt/sablon/$1, derlendigi yola (/w/$1, tmpfs) kopyalanir; bagimliliklar CARGO_HOME'da, ag yok (--offline).
set -o pipefail
. /opt/export-esp.sh >/dev/null 2>&1
cp -a /opt/sablon/$1 /w/$1 && cp /k/main.rs /w/$1/src/bin/main.rs || exit 2
cd /w/$1 && cargo build --release --offline 2>&1 | grep -v "^\s*Compiling\|^\s*Checking"; r=${PIPESTATUS[0]}
[ "$r" = 0 ] || exit $r
elf=$(find target -path "*release/sanal" -type f | head -1)
espflash save-image --chip $1 --merge --flash-mode dio --flash-size 4mb "$elf" /cikti/sanal.merged.bin >/dev/null 2>&1 || exit 3
echo "BITTI $(stat -c %s /cikti/sanal.merged.bin)"
