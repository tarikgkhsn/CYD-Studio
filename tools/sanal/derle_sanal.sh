
set -e
SRC=/home/nvk/cyd-src
ST=$HOME/cydstudio-frozen-sanal
PORTDIR=$HOME/micropython/ports/esp32
BD=$PORTDIR/boards/CYD_SANAL
source /opt/esp/idf/export.sh >/dev/null
rm -rf $ST && mkdir -p $ST/modules
if [ "0" != "1" ]; then
  for f in runtime jobs sysinfo logstore settings netmgr store server bulut kokler ha; do cp $SRC/device/$f.py $ST/modules/; done
  cp $SRC/device/main.py $ST/modules/cyd_main.py   # main.py gomulu: kartta tek satir kalir
  cp $SRC/device/boot.py $ST/modules/cyd_boot.py   # boot.py gomulu: kartta tek satir
  cp $SRC/device/usbkopru.py $ST/modules/          # USB koprusu gomulu
  cp $SRC/boards/cyd/*.py $ST/modules/
  mv $ST/modules/cyd.py $ST/modules/cyd_gercek.py   # sanal cyd.py bunu sarar
  cp $SRC/boards/sanal/*.py $ST/modules/
fi
rm -rf $BD && mkdir -p $BD
cat > $BD/mpconfigboard.h <<'EOF'
#define MICROPY_HW_BOARD_NAME "CYD Studio Sanal"
#define MICROPY_HW_MCU_NAME "ESP32"
EOF
if [ "0" != "1" ]; then
cat >> $BD/mpconfigboard.h <<'EOF'
// Sabit Python heap'i: otomatik buyume (ikiye katlama) DRAM'i yutuyordu.
#define MICROPY_GC_INITIAL_HEAP_SIZE (96 * 1024)
// RTC.memory() 64 bayt (CYD Studio 4 bayt kullanir): RTC yavas bellegi canli log
// alanina (_halka.rtc, ~7 KB) kalir.
#define MICROPY_HW_RTC_USER_MEM_MAX (64)
#define MICROPY_GC_SPLIT_HEAP_AUTO (0)
// py/mpconfig.h bunlari yalniz AUTO acikken tanimliyor; main.c yine kullaniyor.
#define MP_PLAT_ALLOC_HEAP(size) malloc(size)
#define MP_PLAT_FREE_HEAP(ptr) free(ptr)
EOF
# mpconfigport.h AUTO'yu kosulsuz tanimliyor; karta izin veren 2 satirlik koruma.
grep -q "ifndef MICROPY_GC_SPLIT_HEAP_AUTO" $PORTDIR/mpconfigport.h || \
  python3 - "$PORTDIR/mpconfigport.h" <<'PYEOF'
import sys, re
p = sys.argv[1]; s = open(p).read()
s2 = re.sub(r'^(#define MICROPY_GC_SPLIT_HEAP_AUTO\s+\(1\))$',
            r'#ifndef MICROPY_GC_SPLIT_HEAP_AUTO\n\1\n#endif', s, count=1, flags=re.M)
assert s2 != s, 'MICROPY_GC_SPLIT_HEAP_AUTO satiri bulunamadi'
open(p, 'w').write(s2)
PYEOF
grep -n -A2 "ifndef MICROPY_GC_SPLIT_HEAP_AUTO" $PORTDIR/mpconfigport.h | head -3
fi
if [ "0" = "1" ]; then
cat > $BD/mpconfigboard.cmake <<'EOF'
set(SDKCONFIG_DEFAULTS boards/sdkconfig.base boards/sdkconfig.ble)
EOF
else
cat > $BD/mpconfigboard.cmake <<'EOF'
set(SDKCONFIG_DEFAULTS boards/sdkconfig.base boards/sdkconfig.ble boards/sdkconfig.free_ram boards/CYD_SANAL/sdkconfig.cyd)
set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)
EOF
# TLS'i panel acikken sigdirmak (olculdu, 15 Ara 2026): panel+kabuk+normal
# mod calisani varken dahili DRAM 35 KB bos ama en buyuk parca 14 KB; sabit
# 16 KB'lik gelen kayit tamponu ayrilamiyor (ENOMEM). Dinamik tampon kaydin
# boyutu kadar ayirir (kucuk MQTT kayitlari icin kucuk), el sikismadan sonra
# anahtar/sertifika verisini birakir. DYNAMIC_BUFFER DTLS'siz calisir; projede
# DTLS kullanan yok. Gelen tampon ust siniri 16 KB kalir: buyuk kayit gonderen
# siradan HTTPS sunuculari bozulmasin.
cat > $BD/sdkconfig.cyd <<'SDKEOF'
CONFIG_MBEDTLS_SSL_PROTO_DTLS=n
CONFIG_ULP_COPROC_RESERVE_MEM=512
CONFIG_MBEDTLS_DYNAMIC_BUFFER=y
CONFIG_MBEDTLS_DYNAMIC_FREE_CONFIG_DATA=y
CONFIG_MBEDTLS_DYNAMIC_FREE_CA_CERT=y
# QEMU'nun sanal Ethernet'i (open_eth)
CONFIG_ETH_USE_OPENETH=y
SDKEOF
rm -f $PORTDIR/build-CYD_SANAL/sdkconfig   # yeni varsayilanlar uygulansin
printf '# CYD Studio - CYD icin dondurulmus cekirdek (tools/frozen_esp32_build.py uretir).\ninclude("$(PORT_DIR)/boards/manifest.py")\nfreeze("%s/modules")\n' "$ST" > $BD/manifest.py
fi
cat > $BD/board.json <<'EOF'
{"deploy": ["../deploy.md"], "docs": "", "features": [], "id": "CYD_SANAL", "images": [], "mcu": "esp32", "product": "CYD Studio", "thumbnail": "", "url": "", "vendor": "CYD Studio"}
EOF

# network.LAN'a QEMU OpenETH dali (yalniz CONFIG_ETH_USE_OPENETH ile derlenir;
# CYD/OLED derlemelerini etkilemez). MDC/MDIO pinsiz + DP83848 = OpenETH MAC.
grep -q "esp_eth_mac_new_openeth" $PORTDIR/network_lan.c || python3 - "$PORTDIR/network_lan.c" <<'PYEOF'
import sys
p = sys.argv[1]; s = open(p).read()
a = '    #if CONFIG_IDF_TARGET_ESP32 || CONFIG_IDF_TARGET_ESP32P4\n    if (!IS_SPI_PHY(args[ARG_phy_type].u_int)) {'
assert s.count(a) == 1, 'yama yeri bulunamadi'
b = ('    #if CONFIG_ETH_USE_OPENETH\n'
     '    if (self->mdc_pin == -1 && self->mdio_pin == -1 && args[ARG_phy_type].u_int == PHY_DP83848) {\n'
     '        mac = esp_eth_mac_new_openeth(&mac_config);   // QEMU sanal kart\n'
     '    } else\n'
     '    #endif\n')
s = s.replace(a, '    #if CONFIG_IDF_TARGET_ESP32 || CONFIG_IDF_TARGET_ESP32P4\n' + b + '    if (!IS_SPI_PHY(args[ARG_phy_type].u_int)) {')
s = s.replace('#include "esp_eth.h"', '#include "esp_eth.h"\n#if CONFIG_ETH_USE_OPENETH\n#include "esp_eth_mac_openeth.h"\n#endif', 1)
assert 'esp_eth_mac_openeth.h' in s, 'include yeri bulunamadi'
open(p, 'w').write(s)
PYEOF
echo "=== sahne ==="; ls $ST/modules 2>/dev/null | tr '\n' ' '; echo
echo "=== derleme (ilk sefer 10-20 dk) ==="
# C modulleri (cmod/: _ekran cizim surucusu)
CMOD=""
if [ -f $SRC/cmod/micropython.cmake ]; then CMOD="USER_C_MODULES=$SRC/cmod/micropython.cmake"; fi
make -C $PORTDIR BOARD=CYD_SANAL $CMOD -j$(nproc) > $ST/build.log 2>&1 || { tail -40 $ST/build.log; echo "DERLEME BASARISIZ"; exit 1; }
grep -E "^MPY |frozen|firmware.bin|bytes" $ST/build.log | tail -12 || true
B=$PORTDIR/build-CYD_SANAL
test -f $B/firmware.bin || { echo "FIRMWARE YOK"; exit 1; }
if [ "0" != "1" ]; then
echo "=== dondurulan modullerimiz imajda mi ==="
for m in $(ls $ST/modules | sed 's/\.py$//'); do
  if grep -rq "\"$m\.py\"" $B/frozen_content.c; then echo "  [x] $m"; else echo "  [ ] $m  <-- YOK"; exit 1; fi
done
fi
echo "=== onemli sdkconfig degerleri ==="
grep -E "^CONFIG_(MBEDTLS_SSL_PROTO_DTLS|MBEDTLS_DYNAMIC_BUFFER|MBEDTLS_DYNAMIC_FREE_CONFIG_DATA|MBEDTLS_SSL_IN_CONTENT_LEN|LWIP_TCP_WND_DEFAULT|LWIP_TCP_SND_BUF_DEFAULT|LWIP_MAX_SOCKETS|ESP_WIFI_STATIC_RX_BUFFER_NUM|ESP_WIFI_DYNAMIC_RX_BUFFER_NUM|ESP_WIFI_DYNAMIC_TX_BUFFER_NUM|BT_CTRL_RUN_IN_FLASH_ONLY|FREERTOS_PLACE_FUNCTIONS_INTO_FLASH)=" $B/sdkconfig || true
cp $B/firmware.bin $SRC/firmware/micropython-esp32-sanal.bin
echo "=== bitti ==="; ls -l $SRC/firmware/micropython-esp32-sanal.bin
