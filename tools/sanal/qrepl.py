# QEMU'daki MicroPython REPL'ine TCP'den komut gonder, ciktiyi topla.
# Ozel komutlar: "@bekle N" (N sn oku), "@ctrlc" (Ctrl-C gonder)
import socket, sys, time
s = socket.create_connection(('127.0.0.1', 5555), timeout=1)
def oku(sure):
    son = time.time() + sure; buf = b''
    while time.time() < son:
        try:
            d = s.recv(4096)
            if d: buf += d
        except socket.timeout:
            pass
    return buf.decode('latin1')
print(oku(8))
for satir in sys.argv[1:]:
    if satir.startswith('@bekle'):
        print(oku(float(satir.split()[1]))); continue
    if satir == '@ctrlc':
        s.sendall(b'\x03'); print(oku(3)); continue
    s.sendall(satir.encode() + b'\r\n')
    print(oku(4))
