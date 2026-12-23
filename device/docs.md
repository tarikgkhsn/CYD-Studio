<!-- Bu dosya kartin uzerinde durur ve panelin Dokuman sekmesinde gosterilir.
     Ingilizcesi docs_en.md (panel TR/EN secimine gore /api/docs?dil=en).
     Yeni bir Claude Code oturumuna verirken: panelde Dokuman -> Kopyala,
     ya da repodaki README_TR.md ile bu dosyayi goster. -->

# CYD Studio — kart üstü belge

**Ne bu?** Tek kartlı mini bilgisayarlar (ESP32 "CYD", NodeMCU ESP8266, OLED'li
ESP32) için küçük bir işletim sistemi: tarayıcıdan `.py` yazarsın, **Çalıştır**'a
basarsın, proje kartta koşar; loglar, çalışma modları, bekçi, projelerin kendi
web sayfaları, kart başına özellik haritası hepsi içeride. **C++ derlemesi yok** —
firmware'i geliştirici derler, kullanıcı yalnız Python yazar.

**Panel:** http://192.168.0.217/ (CYD) · http://192.168.0.215/ (NodeMCU) ·
**Kaynak:** repo klasörü (`CYD-Studio/`) · Genel tanıtım: `README_TR.md`

Aşağıdaki her sayı kartta **ölçüldü**, tahmin değil (10 Eyl 2026).

---

## 1. İlk 30 saniye

```powershell
cd CYD-Studio
python tools\bootlog.py COM3 20        # reset at, acilis logunu gor
curl http://192.168.0.217/api/status   # panel ayakta mi
```

Panel cevap vermiyorsa kart ya kapalı, ya solo modda, ya açılışta patlamış,
ya da `mpremote` onu REPL'de bırakmış (RTS reset: `deploy.py --reset`).

---

## 2. Deploy — kod nasıl gider

Ortak çekirdek `device/`, kart katmanı `boards/<ad>/cyd.py` (+ sürücüler).
**Her iki kartta çekirdek firmware'e gömülü (frozen):** flash'tan çalışır,
RAM'e girmez. FS'e aynı adlı `.py` atarsan dondurulmuşu **gölgeler** ve
RAM yer — çekirdek değişikliği = yeniden derleme.

```powershell
# CYD (ESP32) - derleme WSL'de, ~3 dk
python tools\frozen_esp32_build.py [--heap 96]
python tools\flash.py COM3 firmware\micropython-esp32-cydstudio.bin --koru   # FS korunur, BOOT basili
python tools\deploy.py --board cyd --port COM3 --frozen --samples --reset    # golgeleri siler

# NodeMCU (ESP8266) - otomatik reset, tus yok
python tools\frozen_esp8266_build.py
python tools\flash_esp8266.py COM3 --koru
python tools\deploy_mpy.py --board nodemcu --port COM3 --frozen --samples --reset
```

`--frozen` olmadan deploy etme: çekirdeği FS'e yazar. Tek dosyayı hızlı
denemek için `mpremote fs cp x.py :x.py` (gölge) olur, ama ölçümler o
durumda yanıltır; sonunda `--frozen` ile temizle.

**Dosya yazarken:** PowerShell `Set-Content -Encoding utf8` BOM ekler →
MicroPython `NameError`. Python'la yaz: `open(p,'w',encoding='utf-8',newline='\n')`.

---

## 3. Flash — CYD'de en kritik bilgi

CYD'nin oto-reset devresi IO0'ı süremiyor: **BOOT basılı tut → RESET
bas-bırak → BOOT'u "yazıldı" denene kadar bırakma**; esptool
`--before no-reset --after no-reset --baud 115200` (flash.py bunu yapar).

- Yazma ortasında port düşerse (`No more data to read`) kart **download
  modunda kalır**: tuşa tekrar gerek yok, `flash.py --koru`'yu hemen yeniden
  çalıştır.
- Yazma sonrası reset yine `boot:0x3 DOWNLOAD_BOOT` diyorsa BOOT hâlâ basılı.
- Geri dönüş: `flash.py COM3 firmware\micropython-esp32.bin --koru` (stok
  v1.28.0) + `deploy.py --board cyd --samples` (frozen'sız).

NodeMCU: `flash_esp8266.py` otomatik resetler; flash sonrası ~10 sn dokunma
(LittleFS formatı).

---

## 4. Bellek gerçeği

ESP32'de iki cep var: **Python heap** (projelerin verisi) ve **dahili DRAM**
(WiFi, soketler, thread yığınları, BLE/TLS). `gc.mem_free()` bol görünürken
thread açılamayabilir. Doğru ölçüm: panelin sistem kutusu ya da `cyd.dram()`.

| CYD | Stok v1.28.0 | **CYD Studio firmware'i** |
|---|---|---|
| Dahili DRAM boş, panel açık | 27,8 KB | **55 KB** |
| Python heap boş | 80 / 137 (otomatik büyür, DRAM'i yutar) | 75 / 94 (**sabit 96 KB**) |
| Aynı anda proje | 1 (2.'si `can't create thread`) | 10 hafif (8 normal + 2 thread), 1,5 KB'lık 8 |

Firmware ne yaptı: çekirdek 12 modül flash'a dondu; heap sabitlendi
(otomatik ikiye katlama DRAM'i 76→12 KB'ye düşürüyordu); lwIP/WiFi
tamponları küçüldü (`sdkconfig.free_ram`); canlı log halkası 250→100 satır
(250 satır 20,7 KB tutup heap'i parçalıyordu); sunucu soket zaman aşımı 5 sn.

Thread yığını **dahili DRAM'den** çıkar: proje başına 10–15 KB. Ekran çizen
proje heap'ten 25–33 KB alır (durunca geri gelir). Sızıntı yok (aynı proje
4 kez aç/kapat → 65,7/65,7/65,9/65,8 KB).

**BLE / HTTPS:** normal modda değil, **Solo**'da (33 / 45 KB bitişik DRAM ister).

---

## 5. Çalışma modları — satırdaki N / T / S cipi

Tıkla: sırayla değişir, dosyaya kayıtlı (`config.json` `modlar`). Varsayılan **N**.
Seçili dosyanın çubuğu: **Kaydet · N|T|S · Çalıştır/Durdur (tek düğme) · Sil** —
koşarken Durdur olur, S seçiliyse "Solo başlat". Ayrı Solo/Durdur düğmesi yok.

| Mod | Nasıl | Heap | Dahili DRAM | Ne için |
|---|---|---|---|---|
| **N Normal** | Tek ortak iş parçacığında asyncio görevi | 2–15 KB | **0** (ortak çalışan bir kez 17 KB) | LED, sensör, küçük sayfa — çoğu şey |
| **T Thread** | Kendi thread'i, GIL ile dilimli | aynı | 10–15 KB | ekran çizen, sleep'siz döngü, ağır hesap |
| **S Solo** | Panel kapalı, kart yeniden başlar, tek proje | hepsi | hepsi | BLE, HTTPS |

Normal modda proje satır satır `async def` içine sarılır (`cyd.sleep` →
`await`), geçici dosyaya akıtılıp `execfile` ile dosyadan derlenir (kaynak
string olarak heap'e girmez). Bekleme çağrısı bir `def` içindeyse dönüşüm
uymaz → proje **kendiliğinden T'de açılır**, log nedenini yazar.

**Gerçekten yan yana mı?** 10 ms'de tur atan proje, turlar arası en uzun boşluk:
tek başına 21 ms; + 4 normal proje 352 ms (tekil sıçramalar: flash'a log);
+ ekran çizen normal proje **973 ms**; + CPU bırakmayan thread **3,4 sn**;
aynı yük, proje T'de: **37 ms**. Kural: ekran çizen ve ağır hesap → T.

**Buton / giriş: yoklama değil kesme.** `b = cyd.buton(22)` (pin ↔ GND),
döngüde `if b.basildi():`. 50 taklit basış, ekran çizen + ağır thread
yanında: yoklama 5/50, **kesme 50/50**. Proje bitince kesme kapanır.

**MQTT: `cyd.mqtt(...)`.** Ayrı import yok, istemci firmware'de. TLS
varsayılan (port 8883). `m = cyd.mqtt('sunucu', kullanici=..., sifre=...,
ca=CA_DER)`, `m.yayinla('ev/mutfak/sicaklik', 23.5)` (sayı, metin, bayt,
sözlük → JSON; `kalici=True`), `m.dinle('ev/+/isik', fn)` (`fn(konu, mesaj)`,
`+` ve `#` jokerleri). Mesajlar `cyd.sleep()` sırasında işlenir; kendi
iş parçacığı yok. Kopunca artan aralıklarla yeniden bağlanır, abonelikleri
yeniler; sunucu bir liste olabilir (biri düşerse sıradaki). Proje durunca
kapanır. Bağlantı mesajları projenin logunda (`[mqtt] ...`). `ca=` verilmezse
bağlantı şifreli ama sunucu kimliği doğrulanmaz. Sunucu boşsa `config.json`:
`mqtt_sunucu`, `mqtt_port`, `mqtt_kullanici`, `mqtt_sifre`, `mqtt_tls`.

**Bildirim, ölçüm, ayar.** Kart Cihazlarım'a bağlıyken: `cyd.bildir('Kapı
açıldı')` hesabına bildirim (tarayıcı/telefon, istersen e-posta; projeden en
çok 10 sn'de bir); `cyd.kaydet('sicaklik', t)` dakikalık özet, sitede grafik
(30 gün); `A = cyd.ayarlar({'esik': 25, 'renk': ['kirmizi', 'yesil']})` panelde
(düzenleyicide ⚙ Ayarlar) ve sitede form olur, kaydedilen değer varsayılanın
üstüne yazılır (`/ayarlar.json`). Bulut kapalıyken bildir/kaydet hiçbir şey
tutmaz. Hata verip duran proje de bildirir (Ayarlar → Cihaz → Proje durunca
bildir). `cyd.olcum('Mutfak OLED', 'sicaklik')` aynı hesaptaki başka bir kartın
son ölçümü (dakikada bir gelir, ilk başta `None`, en çok 8). Zamanlayıcı,
kurallar ve RAM uyarısı sitede çalışır, kart RAM'i harcamaz. Çalıştır'a
basınca panel kodu tarayıp GPIO çakışmasını ve tahmini RAM'i sorar.

**Home Assistant.** Ayarlar → Home Assistant: evdeki MQTT broker'ının
adresi. Kart MQTT discovery ile görünür: her proje bir anahtar, her
`cyd.kaydet` adı bir sensör, RAM/çalışma/sinyal tanı sensörleri. Kapalıyken
modül yüklenmez; açıkken ~5 KB RAM.
Ölçüldü (CYD, panel + kabuk açık): TLS'li bağlantı ~5 KB dahili DRAM, el
sıkışma 1,5 sn, 10 dk kopmadan, DRAM sabit; broker yeniden başlayınca
kendiliğinden döndü. Örnek: `ornek_mqtt.py`.

**Saat:** WiFi'ye bağlanınca NTP ile ayarlanır (UTC). TLS sertifika
doğrulaması tarihe bakar; saat 2000'de kalırsa geçerli sertifika da
reddedilir. Kapatmak: `config.json` → `ntp: false`.

**Durdurma:** `should_stop()` dinleyen 3 sn içinde çıkar; dinlemeyen normal
görev iptal edilir (`finally` çalışır); hiç `await` etmeyen proje ortak
çalışanı kilitler → 5 sn sonra kart resetlenir (panel bu sırada cevap verir).
Durdur'dan sonraki ilk `sleep` `False` döner (temizliğini yap); proje yine
uyumak isterse orada biter: `while True: ... time.sleep(1)` da durur.
Thread'de de aynı; yalnız hiç `sleep` etmeyen döngü durdurulamaz: tek
çalışan oysa reset, başkaları varsa "takıldı" + zorla düğmesi.

ESP8266: N = sunucunun asyncio döngüsünde görev (thread yok, T cipi yok), S var.
Ölçüldü (10 Eyl 2026): 3 normal proje yan yana, heap 19 → 9 KB (proje başına
2,5–5 KB), panel en uzun 0,69 sn; test_beraber 10/10, test_kesici 13/13.
Pratik sınır 3 proje (24 KB heap; panelde "Aynı anda proje: 3"). Bekleme `def`
içindeyse eski satır içi yol (tek proje) kullanılır. Sade panelde de Tümünü durdur var.

---

## 6. Proje yazma

```python
import cyd
d = cyd.display()                  # ekran (tembel)
while not cyd.should_stop():       # ZORUNLU: Durdur'a saygi
    ...
    cyd.sleep(0.1)                 # durdurulabilir bekleme
```

`print()` panele ve kalıcı loga akar. `should_stop()` global olarak da var.

| `cyd.` | |
|---|---|
| `display(rot=None,bgr=None)` · `touch()` · `set_display()` | ekran, dokunmatik |
| `led(r,g,b)` · `led_off()` · `light()` · `beep(f,ms)` | kart üstü RGB LED, LDR (0–4095, büyük=karanlık), hoparlör |
| `buton(pin, fn=None, aktif=0, sekme_ms=40)` | kesmeli buton: `.basildi()`, `.sayac`, `.basili()` |
| `rota('/yol', fn)` · `rota_sil()` · `rotalar()` | projenin web sayfası **ana portta**: `fn(istek)` → str=html, dict=json; `istek['sorgu']` |
| `sleep(sn)` · `should_stop()` · `job_name()` | |
| `dram()` · `wifi()` · `mount_sd()` | boş dahili DRAM; bağlı STA; SD → `/sd` |
| `claim_display()` | ekran sahipliği; ikinci proje çizerse loga uyarı |

**Yapılmayacaklar:** ikinci HTTP sunucusu açma (`cyd.rota` kullan — ikinci
soket DRAM'i tüketip paneli kilitledi); `wlan.active(False)`; `machine.reset()`;
sleep'siz sonsuz döngü (N'de komşuları bekletir, T'de Durdur reset atar).

Örnekler `/projects`'te: `buton_ornek.py`, `yuk_kontrol.py` (`/yuk` sayfası),
`gece_lambasi.py`, `hareket_led.py`, `sicaklik_led.py`, `kopru_uart.py` …

**Depolama (Ayarlar → Depolama):** Otomatik (SD varsa SD) | Hep flash | Hep SD;
projeleri flash ↔ SD taşı (kopyalar, doğrular, kaynağı siler; çalışan proje
varken yapılmaz). Canlı geçiş, reset gerekmez. SD yoksa 'sd' ayarı flash'a
düşer ve loga yazar. SD yuvası olmayan kartta kutu gizli.

**Ekran kabuğu (yalnız CYD):** kartın kendi ekranı küçük bir masaüstü:
Projeler (▶/■, N/T/S cipi, ★ açılışta çalışsın), Görevler, Ayarlar (parlaklık,
ekran uykusu, dokunma sesi, yön, işlemci, yeniden başlat), Ağ, Sistem, Kayıt,
Atölye, Uyku (ekranı hemen kapatır; dokununca açılır).
**BOOT tuşu = ana ekran.** Kendi iş parçacığı yok, sunucunun boş turuna takılır
(bostaki maliyet: bir pin okuması). Projen `cyd.display()` / `cyd.touch()`
çağırınca kabuk çekilir, dokunmatiği okumaz; proje bitince ana ekran geri gelir.
BOOT'a basmak ekranı tutan projeyi durdurur, arka plandakiler çalışmaya devam
eder. Ayarlar → açılış ekranı kapalıysa (`splash: false`) kabuk da açılmaz.
Parlaklık **oto** seçilince ışık sensöründen (LDR, GPIO34) 3 sn'de bir ayarlanır.
Ayarlar 2. sayfa: **Depolama** (otomatik/flash/SD), **Projeleri taşı**,
**Web paneli** aç/kapa (soket kapanır, DRAM boşalır; ekran ve USB köprüsü
çalışır), **WiFi** aç/kapa.

**Atölye (ekrandan):** cyd.nuvaka.com Atölye'sinde ara (ekran klavyesi),
yeni/popüler/indirilen sırala, **süz** ile kart türü ve kategori seç, projeyi aç, **İndir** ya da
**İndir+çalıştır**. Aynı adlı dosya varsa önce sorar. HTTPS sertifika
doğrulamalı (kök sertifikalar firmware'de), saat NTP'den gelir. Ölçüldü: arama
~2,7 sn, 1,7 KB dosya ~3 sn; istek sırasında ~8 KB DRAM, sonra geri bırakılır.

**Açılış (★) kuralları** — panel ve ekran aynı kuralları uygular, ihlalde ne
yapılacağını sorar:
- Solo proje açılışta **tek başına** çalışır: ★'lıyken başka ★ olmaz.
- Açılışta en fazla **2 thread** projesi (CYD); ESP8266'da thread yok.
- ★'lı solo proje her açılışta doğrudan solo başlar.

**Güvenli açılış** (kilitlenen ★ projesi kurtarma, yeniden kurulum gerekmez):
- Açılışta ekranda "atlamak için BOOT" yazarken (2 sn) BOOT'a bas.
- Solo modda proje çalışırken BOOT'a bas → kart panelle yeniden açılır.
- Üst üste 3 açılış 20 sn sağlıklı çalışamazsa kendiliğinden güvenli açılır.

Dokunmatik bu kartta eksenleri değişik ve ters okuyor; kabuk bunu düzeltir.
Başka bir CYD sürümünde kayarsa `config.json`: `dokunma_degis`,
`dokunma_ters_x`, `dokunma_ters_y` (true/false).

---

## 7. Ağ

Statik IP `192.168.0.217/24`; bağlanamazsa **CYD-Studio** / `cyd12345` AP'si
→ `192.168.4.1`. Normal modda `http` ✅, `https` ✅ (dinamik TLS tamponu, panel açıkken), ham soket ✅,
NTP ✅, BLE Solo'da. Büyük dosya: `requests` gövdeyi RAM'e alır — ham soketle
parça parça (`ornek_sunucuya_yukle.py`, 22 KB DRAM'le 9690 B doğrulandı).
Yok: kamera modülü, WireGuard, Node.js/C#.

Aynı ağ adını yayınlayan birden çok erişim noktası varsa (mesh, tekrarlayıcı)
kart tarar ve **en güçlüsüne** bağlanır. WiFi bekçisi 5 sn'de bir bakar: kopunca
yeniden bağlanır; bağlı görünüp trafik geçmiyorsa (NTP/DNS üst üste 3 kez
başarısız) o noktayı kötü sayar ve bir sonrakine geçer. Ağ olayları zaman
damgasıyla `/logs/ag.log`'a hemen yazılır (panel → Kayıt → ag).

---

## 8. HTTP API

| Uç | İş |
|---|---|
| `GET /api/status` | işler (`mod` dahil), `sys` (heap/DRAM/flash/rssi), `net`, `autostart`, `rotalar` |
| `GET /api/list` | dosyalar + `modlar` |
| `GET /api/log?since=N[&source=]` · `POST /api/log/clear` | canlı log (100 satır halka) |
| `GET /api/log/file?name=` · `/api/log/files` · `POST /api/log/file/clear` | kalıcı log (8 KB/proje) |
| `GET /api/file?name=` · `POST /api/save?name=` · `delete` · `rename` | |
| `POST /api/run?name=[&mod=]` · `stop` · `stopall` | |
| `POST /api/mod?name=&mod=normal\|thread\|solo` | dosyanın kalıcı modu |
| `POST /api/solo?name=&wifi=0\|1` · `POST /api/autostart?name=&on=` | |
| `GET /api/rotalar` · `GET /<rota>` | projelerin sayfaları |
| `GET/POST /api/wifi` · `GET /api/scan` · `POST /api/reset` · `force` · `eval` | |
| `GET/POST /api/depolama[?mod=]` · `POST /api/tasi?hedef=sd\|flash` | projeler flash mı SD mi; taşıma |
| `GET /api/caps` · `GET /api/docs[?dil=en]` | özellik haritası; bu belge |

---

## 9. Bilinen tuzaklar

- Panel yönü `rotation=0`, `bgr=False`, 320×240 (doğrulandı — dokunma). MISO
  bağlı, geri okuma var ama 8 MHz'de gürültülü: 4 MHz ve 3 okumanın çoğunluğu.
- Modül adı ≠ klasör adı (`projects.py` + `/projects` çakıştı → `store.py`).
- SD yalnız VSPI (slot 3); slot 2 ekranın hattı, denersen ekran ölür. SD
  takılı değilken `os.statvfs('/sd')` köke düşer (sahte pozitif).
- `mpremote` kartı REPL'de bırakır; `--reset` şart.
- Kesici (ESP8266) bloke eden C çağrısının içine giremez (uart.write, büyük SPI).

---

## 10. Dosya haritası

Kartta: `boot.py main.py index.html docs.md docs_en.md config.json /projects /logs`
(çekirdek firmware'de: `runtime jobs server store netmgr sysinfo settings
logstore cyd` + sürücüler).

**C kısmı (`cmod/`):** Sistemin temeli Python; yalnız sıcak yol C'de.
`_ekran` (ESP32 firmware'i) ILI9341 çizimini yapar: doldurma, 8x8 yazı ve
büyütme, yuvarlak kutu, ikon, piksel, çizgi, flash'tan resim. `ili9341.py`
varsa onu kullanır, yoksa (simülatör, eski imaj) aynı işi Python'da yapar;
projelerin kodu değişmez. Ölçüldü (CYD): 36 harf 165 → 2,9 ms, yuvarlak kutu
40 → 2,7 ms, ana ekran ~105 ms, tam ekran doldurma 36 ms (40 MHz SPI tavanı
~31 ms). Kabuğun boş turu 0,39 → 0,07 ms. C'yi değiştirince
`tools/ekran_dogrula.py` iki yolun çizdiğini ekrandan geri okuyup
karşılaştırır.

PC `tools/`: `deploy.py` (`--frozen --reset`), `deploy_mpy.py` (ESP8266),
`frozen_esp32_build.py`, `frozen_esp8266_build.py`, `flash.py --koru`,
`flash_esp8266.py`, `bootlog.py`, `run_once.py`, `solo_run.py`,
`ekran_dogrula.py`, `test_beraber.py`, `test_kesici.py`, `test_multi.py`, `upload_server.py`.

---

## 11. Doğrulanmış durum ve açık işler

| | |
|---|---|
| CYD özel firmware (frozen + sabit heap + buton) | ✅ 10 Eyl 2026 |
| `test_beraber` / `test_kesici` | ✅ 10/10, 13/13 (her iki kart) |
| 7 proje yan yana (N), buton kesmesi yük altında | ✅ 50/50 |
| Panel açık, kabuk açık: 8N+2T hafif proje / 8N 1,5 KB'lık proje (15 Ara) | ✅ 10 / 8, panel 0 hata |
| Kabuk kapalı, log kısık: 8N+2T 1,5 KB'lık proje (15 Ara) | ✅ 10, panel 0 hata |
| ESP8266 frozen, beraber mod, kesici | ✅ 24,7 KB boş |
| Ekran, dokunmatik, BLE (solo), HTTPS (solo), NTP | ✅ |

Açık: ESP8266'da çoklu normal proje + sade panele N/S cipi; SD kart (slot 3)
testi; ikinci ESP32 (OLED, USB'si bozuk) — güç sorunu çözülürse panele "vekil"
olarak eklenir (proje sayısı artar, tek projenin RAM'i artmaz); kamera için
özel derleme.
