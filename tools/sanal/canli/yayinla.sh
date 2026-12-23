#!/bin/bash
# Sanal kart kodunu iki kosturucu makinesine guvenle yukler (toplu deneme dahil). Calisan kartlar acik kalir:
# - .so bellek eslemeli kullaniliyor: ustune yazmak calisan kartlari dusurur (21 Ara 2026, SIGILL).
#   Yanina kopyalanir, tek hamlede yerine konur (mv): calisanlar eski dosyayla devam eder.
# - Python dosyalari kart acilirken okunur: yeni kod yalniz yeni acilan kartlara gider.
# - Koşturucu yeniden BASLATILMAZ (kartlari oldurur); kosturucu.py degistiyse --kosturucu ver.
# Kullanim: yayinla.sh [cydmodel.so yolu] [--kosturucu]
set -e
cd "$(dirname "$0")"
HEDEFLER=${HEDEF:-cyd@87.192.36.134 cyd@176.98.42.10}      # iki makine; HEDEF=... ile yalniz biri
KLASOR=/opt/cyd-runner; SO=${1:-cydmodel.so}
S() { ssh -p 22170 -o ConnectTimeout=20 "$@"; }
DOSYALAR="kart.py modeller.py kosturucu.py cydmodel.c"
[ -f "$SO" ] && DOSYALAR="$DOSYALAR $SO"
for H in $HEDEFLER; do
  echo "== $H"
  # once hepsi gecici klasore; yarida kalan kopya calisan dosyalara dokunmaz
  S $H "rm -rf $KLASOR/.yeni && mkdir -p $KLASOR/.yeni/canli"
  scp -q -P 22170 -o ConnectTimeout=20 $DOSYALAR $H:$KLASOR/.yeni/canli/
  scp -q -P 22170 -o ConnectTimeout=20 ../sunucular.py ../havuz.py ../kopru.py $H:$KLASOR/.yeni/
  S $H "cd $KLASOR/.yeni && for f in canli/* *.py; do mv -f \$f ../\$f; done && rm -rf $KLASOR/.yeni && md5sum $KLASOR/havuz.py $KLASOR/canli/kosturucu.py | cut -c1-12"
  if [ "$2" = "--kosturucu" ]; then      # sirayla: biri yeniden baslarken yeni kartlar otekinde acilir
    S $H 'sudo systemctl restart cyd-canli cyd-sanal'; echo "kosturucu yeniden basladi (bu makinedeki acik kartlar kapandi)"; sleep 20
  fi
done
