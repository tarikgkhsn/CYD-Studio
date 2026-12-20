# Sanal kart (QEMU)

CYD Studio'yu gerçek kart olmadan çalıştırmak için: Espressif'in QEMU'sunda ESP32 makinesi,
`boards/sanal` kart tanımıyla derlenmiş firmware (`firmware/micropython-esp32-sanal.bin`).

- **Ekran, dokunmatik, LED, ışık, hoparlör** sanal: projeler gerçek kartla aynı `cyd` API'sini görür.
  Ekran piksel tutmaz, çizim komutlarını kaydeder (sitenin ekran yansıtma biçimi).
  `cyd.sanal_durum()` hepsini döndürür; `cyd.isik_ayarla(n)`, `cyd.touch().bas(x, y)` dışarıdan sürer.
- **SD yok:** QEMU'nun ESP32 makinesinde SPI veri yolu yok (ekran ve SD SPI'da beklerken C seviyesinde
  takılıyordu).
- **Ağ WiFi değil, sanal Ethernet (OpenETH):** firmware'de `network.LAN`'a eklenen dal, QEMU'nun kullanıcı
  ağından DHCP ile 10.0.2.15 alır; internete çıkar (NTP, HTTPS).
- **RAM gerçek karttan farklıdır:** WiFi yığını yok. Göreli ölçüm için kullan, mutlak sayı için değil.

Dosyalar:

| | |
|---|---|
| `Dockerfile` | `cyd-qemu:1` imajı: ESP-IDF v5.5.1 + qemu-xtensa |
| `derle_sanal.sh` | Firmware derlemesi (nvk-build, `espressif/idf:v5.5.1`); CYD derlemesinden türetildi |
| `hazirla.sh` | 4 MB flash görüntüsü, firmware 0x1000'e |
| `qrepl.py` · `calistir2.sh` | REPL'e TCP'den komut (`@bekle N`, `@ctrlc`) |
| `proje_dene.sh` | Projeyi aç → yükle → çalıştır → log + sanal donanım → durdur |
| `deneme_ekran.py` | Örnek proje |

Ölçüldü (21 Ara 2026): açılış ~40 sn, boş Python RAM'i 110 KB (proje çalışırken 93 KB), proje
yükle/çalıştır/durdur HTTP üzerinden; Durdur'a uyma ve `finally` gerçek kartla aynı.
