#!/bin/bash
# Kapsayicida: /k/main.c -> /cikti/sanal.merged.bin. Hedef: $1 (esp32 | esp32c3).
# Onceden derlenmis sablon /opt/sablon/$1, derlendigi yola (/w/$1, tmpfs) kopyalanir: yalniz main.c artimli derlenir.
set -o pipefail
. /opt/esp/idf/export.sh >/dev/null 2>&1
cp -a /opt/sablon/$1 /w/$1 && cp /k/main.c /w/$1/main/main.c || exit 2
cd /w/$1 && idf.py build 2>&1 | grep -v "^-- " ; r=${PIPESTATUS[0]}
[ "$r" = 0 ] || exit $r
cd build && python -m esptool --chip $1 merge_bin --fill-flash-size 4MB -o /cikti/sanal.merged.bin @flash_args >/dev/null || exit 3
echo "BITTI $(stat -c %s /cikti/sanal.merged.bin)"
