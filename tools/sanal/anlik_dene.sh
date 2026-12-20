#!/bin/bash
# Anlik goruntu denemesi: bir kart ac -> CYD Studio hazir -> savevm 'hazir' -> kapat;
# sonra ayni goruntuden -loadvm ile ac ve panel API'si cevap veriyor mu, ne kadar surede.
cd "$(dirname "$0")"
SK=$PWD/soket; mkdir -p $SK
rm -f hazir.qcow2
docker run --rm --user $(id -u):$(id -g) -v "$PWD":/w -w /w cyd-qemu-kucuk:1 qemu-img create -q -f qcow2 -F raw -b flash.bin hazir.qcow2 && ls -l hazir.qcow2
ac() {  # $1 ad, $2 ek argumanlar
  rm -f $SK/$1.sock $SK/$1.mon
  docker rm -f $1 >/dev/null 2>&1
  docker run -d --name $1 --network none --cpus=1 --memory=384m -v "$PWD":/w -v $SK:/s -w /w cyd-qemu-kucuk:1 \
    qemu-system-xtensa -nographic -machine esp32 -icount shift=3,sleep=on -accel tcg,tb-size=64 \
    -drive file=/w/hazir.qcow2,if=mtd,format=qcow2 -nic none \
    -serial unix:/s/$1.sock,server,wait=off -monitor unix:/s/$1.mon,server,wait=off $2 >/dev/null
  for i in $(seq 50); do test -S $SK/$1.sock && break; sleep 0.1; done
}
mon() { python3 -c "
import socket,time,sys
s=socket.socket(socket.AF_UNIX); s.connect('$SK/$1.mon'); s.settimeout(1); time.sleep(0.5)
try: s.recv(4096)
except Exception: pass
s.sendall(b'$2\n'); b=b''; t=time.time()
while time.time()-t<${3:-60}:
    try:
        d=s.recv(4096); b+=d
        if b.rstrip().endswith(b'(qemu)') and len(b)>10: break
    except socket.timeout: pass
print('monitor:', b.decode('latin1').strip()[-200:])"; }
echo "== 1) ilk acilis ve hazirlik"
ac sk-a
python3 - <<'P'
import sys, json, time; sys.path.insert(0, '.')
from kopru import SanalKart
k = SanalKart(soket='soket/sk-a.sock')
t = time.time(); assert k.bekle('>>> ', 40)
ayar = {'wifi': False, 'usb_kopru': True, 'ble': False, 'splash': False, 'hostname': 'sanal'}
k.repl("f=open('config.json','w');f.write(%r);f.close()" % json.dumps(ayar), "f=open('boot.py','w');f.write('import cyd_boot\\n');f.close()")
k.yaz(b'import cyd_main\r\n'); assert k.bekle('=== hazir ===', 90); time.sleep(2)
print('hazir', round(time.time() - t, 1), 'sn;', k.json('GET', '/api/status')[0])
P
mon sk-a "savevm hazir" 120
docker rm -f sk-a >/dev/null
echo "== 2) anlik goruntuden acilis"
T0=$(date +%s.%N)
ac sk-b "-loadvm hazir -snapshot"
python3 - "$T0" <<'P'
import sys, time; sys.path.insert(0, '.')
from kopru import SanalKart
t0 = float(sys.argv[1])
k = SanalKart(soket='soket/sk-b.sock')
d, r = k.json('GET', '/api/status', sn=15)
print('loadvm sonrasi /api/status:', d, 'uptime', r['sys']['uptime'], 'ram_bos', r['sys']['ram_free'], '- %.1f sn' % (time.time() - t0))
P
docker logs sk-b 2>&1 | tail -3
docker rm -f sk-b >/dev/null
