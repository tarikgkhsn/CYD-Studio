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
| `havuz.py` · `kopru.py` | Toplu deneme (`/api/sanal/isler`): iki kosturucu makinesinde `cyd-sanal.service` |
| `altin_hazirla.sh` | Hazır kartların açıldığı `altin.bin` |
| `cyd-qemu-esp.patch` · `Dockerfile.kucuk` | Yamalı QEMU ve çalışma imajı `cyd-qemu-kucuk:2` |

Ölçüldü (21 Ara 2026): boş Python RAM'i 110 KB (proje çalışırken 93 KB), proje
yükle/çalıştır/durdur HTTP üzerinden; Durdur'a uyma ve `finally` gerçek kartla aynı.

### Hızlı QEMU (`cyd-qemu-esp.patch`, 23 Ara 2026)

espressif/qemu `esp-develop-9.2.2-20261109` üstüne, `canli/cyd-qemu.patch` ile aynı düzeltmeler (flash önbelleği
haritada kalır, çekirdek geçişi 1 ms, kaçan CCOMPARE hemen tetiklenir, TG1 bekçisi 20 kat uzun). `-icount` kalktı.
Açılış 36,6 → 4,5 sn, bir deneme 47 → 11 sn. 11 proje türü x 5 = 55/55 doğru sonuç; 11 kart birden açılırken en uzun 6,9 sn.

    git clone -b esp-develop-9.2.2-20261109 https://github.com/espressif/qemu && cd qemu
    git apply ../cyd-qemu-esp.patch && mkdir build && cd build
    ../configure --target-list=xtensa-softmmu --without-default-features --enable-system --enable-tcg \
      --enable-gcrypt --enable-slirp --disable-werror --disable-docs --disable-tools && ninja

İkili ve `share/qemu` (ROM dosyaları) `qemu3/` altına konur, `Dockerfile.kucuk` derlenir. Geri dönüş: `SANAL_IMAJ=cyd-qemu-kucuk:1`
(eski `havuz.py` ve `altin.bin` ile birlikte).

## Canli sanal kart (laboratuvar) — `canli/`

Sitedeki /tr/sanal-kart/ sayfasi: kullanici karti ve modulleri secer, kablolar, kart **canli** calisir.
Toplu is API'sinden (havuz.py) farki: firmware'e dokunulmaz, kart pin duzeyinde emule edilir.

- QEMU: [lcgamboa/qemu](https://github.com/lcgamboa/qemu) `picsimlab-esp32` dali, `libqemu-xtensa.so`
  olarak (GPL-2; kaynak oradan, `build_libqemu-esp32.sh`). Makine `esp32-picsimlab`: GPIO, SPI, I2C,
  UART ve LEDC olaylari geri cagri olarak disari cikar; sanal Wi-Fi (PICSimLabWifi) ve OpenETH var.
- `kart.py`: kapsayici icinde bir kart. Modeller (`modeller.py`): ILI9341 (SPI, CS=GPIO15, DC=GPIO2),
  XPT2046 (yazilim SPI, bit bit), SSD1306 / BMP280 / AHT20 (I2C). Durum ~8 Hz toplu olarak unix
  soketine; kontrol ayni soketten (satir satir JSON, dosyanin basinda). `--kur paket.json` altin goruntu.
- `kosturucu.py`: iki makinede (tr2 ana, tr yedek) `cyd-canli.service`; biri olurse yeni kart otekinde acilir. Hazir kart havuzu (`CANLI_HAVUZ`), sunucuya tek WebSocket
  (`/api/sanal/kosturucu/ws`), oturum basina kart; guc kes/ac, yeniden kur, panel vekili (`hostfwd`).
- Imaj `cyd-lcg:2` (ubuntu 24.04 + calisma kutuphaneleri + /opt/lcg). Altin goruntuler
  `/opt/cyd-runner/altin/<kart>_<yazilim>.bin`; CYD Studio olanlar gercek kurulum paketiyle hazirlanir.

### Emulator yamasi (`canli/cyd-qemu.patch`, 23 Ara 2026)

lcgamboa/qemu `1d913c1` ustune. Acilis 75-125 sn -> 8-10 sn, "calistir" 15-30 sn -> 0,4 sn (kart icinde):

1. **Flash onbellegi haritada kalir** (`esp32_dport.c`). ESP-IDF her flash isleminde onbellegi kapatip aciyor; model
   her seferinde bolgeyi haritadan cikarip butun bellek haritasini yeniden kuruyordu. En buyuk kazanc.
   Bedeli: onbellek kapaliyken flash'a dokunan hatali firmware burada cokmez, gercek kartta coker.
2. **Cekirdek gecisi 100 ms yerine 1 ms** (`TCG_KICK_PERIOD`; `CYD_KICK_US` ile degisir): bir cekirdek oburunu beklerken
   100 ms bosa donuyordu.
3. **Kacan CCOMPARE hemen tetiklenir** (`op_helper.c`). esp_pm hiz degistirirken tiki 4 us sonraya kuruyor; sunucu o anda
   bizi bekletirse hedef gecmiste kaliyor, tik 18 sn gelmiyor, kart kilitleniyordu. Aralikli "Cache error" panikleri buydu
   (kesme bekcisi; ESP-IDF ayni kesme hattini paylastigi icin adini yanlis soyluyor).
4. Kesme bekcisi (TG1) 20 kat uzun: sunucu yogunken saglam karti resetlemesin.
5. `qemu_picsimlab_set_pin_hizli` (DHT22 icin, 21 Ara).

**Derleme `--enable-debug` OLMADAN:** `build_libqemu-esp32.sh`'taki `--enable-debug --enable-debug-info` -O0 ve ic
denetimler demek; `--disable-debug-info` ile degistir. Sonra `strip --strip-unneeded`, `/opt/lcg`'ye kopyala, yeni etiket.
Dayaniklilik testi: 0,6-1 cekirdekte 10-14 kart birden, 150+ acilis, sifir panik beklenir.

Olculen (23 Ara 2026): Wi-Fi'li CYD acilisi ~8 sn; saf Python dongusu gercek ESP32'nin yaklasik yarisi hizinda.
Dikkat: reset GPIO giris seviyelerini sifirlar; kart.py BOOT/PENIRQ gibi girisleri duzenli yeniden verir
(yoksa dokunmatik durmadan okunur, bir cekirdek gider). UART'a yazarken BQL tutulmali.

`cydmodel.c` (pin tablosu, ILI9341, bit bit XPT2046, UART halkasi) C'de: Python geri cagrilari tam ekran
cizimde ~150 bin cagri demekti, ekran saniyelerce gecikiyordu. Derleme (kapsayiciyla ayni glibc, ubuntu 24.04):
`gcc -O2 -shared -fPIC -o cydmodel.so cydmodel.c`; `.so` `canli/` klasorune (`/opt/cyd-runner/canli/`) konur.
Panelin statik dosyalari (`index.html`, belgeler) `paket_<kart>.json`'dan verilir: emule Wi-Fi ~3 KB/sn.

## ESP32-C3'te CYD Studio (21 Ara 2026)

- Firmware `firmware/micropython-esp32c3-cydstudio.bin`: OLED firmware'iyle ayni dondurulmus cekirdek,
  ESP32_GENERIC_C3 tabani, C modulleri `cmod/c3.cmake` (`_bellek`, `_halka` C surumu, RTC alani 2 KB).
  nvk-build'de `derle_oled.sh`'in C3 karsiligi (`C3_STUDIO` kart klasoru) ile derlendi.
- Altin goruntu `altin/c3_cyd.bin`, paket `canli/paket_c3.json` (devkit paketi + `cpu_freq 160`,
  `wifi: false`): emule C3'te Wi-Fi modeli yok (eFuse assert), Wi-Fi acilirsa acilis takiliyor.
  Panel USB koprusunden calisir (`--yolak oto` C3'te hep kopru).

## DHT22: hassas zaman kipi

- Seviye kartin kendi saatinden (QEMU_CLOCK_VIRTUAL, `cm_saat`) hesaplanir (HC-SR04 de).
- Normal kipte 10 okumanin ~4'u basarili (emulator ceviri takilmalari 100 us penceresini kaciriyor).
  Komut sayaciyla (`--icount 3`) 8/10; kart ~2,5x yavas. Sitede DHT22 eklenince kart bu kipte
  yeniden acilir (`{"t":"hassas","acik":true}`), dosyalar korunur.

## Altin goruntuleri yeniden uretmek (21 Ara 2026)

Firmware degisince (`firmware/*.bin`) altin goruntuler yenilenir. Bos 4 MB flash'a firmware konur (ESP32 0x1000,
C3 0x0), sonra `kart.py --kur paket_<kart>.json` kurulum paketini ham REPL'den yazar. Paketin `ayar`'inda sanal
karta ozgu degerler olmali (yoksa kart AP kipine duser, panel bekcisi projeyi baslatirken karti resetler):

    CYD / OLED / DevKit: {"wifi": true, "ssid": "PICSimLabWifi", "password": "", "ble": false, "hostname": "sanal",
                          "internetsiz": true, "panel_bekci_sn": 90}
    C3:                  {"cpu_freq": 160, "wifi": false, "panel_bekci_sn": 90}   (emule C3'te Wi-Fi yok)

Ayni paketler `/opt/cyd-runner/canli/paket_<kart>.json` olarak panelin statik dosyalari icin de kullanilir.
IKI makinede de yerine koy (yanina kopyala + `mv`); sonra `yayinla.sh ... --kosturucu` (havuz yeni goruntuden dolar).
