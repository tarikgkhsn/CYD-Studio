#!/bin/bash
# Sanal kartta proje dene: QEMU'yu ac, CYD Studio'yu baslat, projeyi HTTP ile yukle,
# calistir, logu ve sanal donanimi oku. Kullanim: ./proje_dene.sh proje.py [saniye]
cd "$(dirname "$0")"
P=${1:?proje.py}; SURE=${2:-15}; AD=$(basename "$P")
./hazirla.sh >/dev/null
docker rm -f cyd-sanal >/dev/null 2>&1
docker run -d --name cyd-sanal --network host -v "$PWD":/w -w /w cyd-qemu:1 \
  qemu-system-xtensa -nographic -machine esp32 -drive file=flash.bin,if=mtd,format=raw \
  -nic user,model=open_eth,hostfwd=tcp:127.0.0.1:18080-:80 \
  -serial tcp:127.0.0.1:5555,server,wait=off -monitor none > /dev/null
sleep 3
python3 qrepl.py 'f=open("boot.py","w");f.write("import cyd_boot\n");f.close()' 'import cyd_main' '@bekle 40' > acilis.log
K=http://127.0.0.1:18080
echo "== durum"; curl -s -m 10 $K/api/status | python3 -c "import json,sys;d=json.load(sys.stdin)['sys'];print('ram_bos',d['ram_free'],'uptime',d['uptime'])"
echo "== yukle"; curl -s -m 10 -X POST --data-binary @"$P" "$K/api/save?name=$AD"; echo
echo "== calistir"; curl -s -m 10 -X POST "$K/api/run?name=$AD"; echo
sleep "$SURE"
echo "== log"; curl -s -m 10 "$K/api/log?since=0" | python3 -c "
import json,sys;d=json.load(sys.stdin)
for l in d.get('lines',d.get('log',[])):
    if l[1] in ('$AD','sistem'): print(l)"
echo "== sanal donanim"; curl -s -m 10 -X POST --data-binary 'import cyd,json,gc
gc.collect()
d=cyd.sanal_durum(); d["ram_bos"]=gc.mem_free()
raise Exception(json.dumps(d))' $K/api/eval | python3 -c "import json,sys;print(json.loads(json.load(sys.stdin)['error']))"
echo "== durdur"; curl -s -m 10 -X POST "$K/api/stop?name=$AD"; echo; sleep 4
curl -s -m 10 "$K/api/log?since=0" | python3 -c "
import json,sys;d=json.load(sys.stdin)
print([l for l in d.get('lines',d.get('log',[])) if l[1]=='$AD'][-2:])"
docker rm -f cyd-sanal >/dev/null
