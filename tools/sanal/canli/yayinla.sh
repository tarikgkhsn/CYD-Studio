#!/bin/bash
# Canli sanal kart kodunu tr2'ye guvenle yukler. Calisan kartlar acik kalir:
# - .so bellek eslemeli kullaniliyor: ustune yazmak calisan kartlari dusurur (21 Ara 2026, SIGILL).
#   Yanina kopyalanir, tek hamlede yerine konur (mv): calisanlar eski dosyayla devam eder.
# - Python dosyalari kart acilirken okunur: yeni kod yalniz yeni acilan kartlara gider.
# - Koşturucu yeniden BASLATILMAZ (kartlari oldurur); kosturucu.py degistiyse --kosturucu ver.
# Kullanim: yayinla.sh [cydmodel.so yolu] [--kosturucu]
set -e
cd "$(dirname "$0")"
HEDEF=${HEDEF:-cyd@176.98.42.10}; PORT=${PORT:-22170}; KLASOR=/opt/cyd-runner/canli
SO=${1:-cydmodel.so}
DOSYALAR="kart.py modeller.py kosturucu.py cydmodel.c"
[ -f "$SO" ] && DOSYALAR="$DOSYALAR $SO"
for f in $DOSYALAR; do scp -q -P $PORT "$f" "$HEDEF:$KLASOR/.$(basename $f).yeni"; done
scp -q -P $PORT ../sunucular.py "$HEDEF:/opt/cyd-runner/.sunucular.yeni"
ssh -p $PORT $HEDEF "mv -f /opt/cyd-runner/.sunucular.yeni /opt/cyd-runner/sunucular.py; cd $KLASOR && for f in $(for f in $DOSYALAR; do printf '%s ' $(basename $f); done); do mv -f .\$f.yeni \$f; done && ls -la --time-style=+%H:%M:%S cydmodel.so kart.py"
if [ "$2" = "--kosturucu" ]; then ssh -p $PORT $HEDEF 'sudo systemctl restart cyd-canli'; echo "kosturucu yeniden basladi (acik kartlar kapandi)"; fi
