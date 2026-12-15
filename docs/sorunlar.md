# CYD Studio — yaşanan sorunlar ve çözümleri

> English: [problems.md](problems.md)

Kartta karşılaşılan sorunlar: **belirti → sebep → çözüm → nasıl doğrulandı**.
Ölçümler CYD (ESP32-2432S028R) üzerinde, MicroPython v1.28.0 CYD Studio
firmware'i ile yapıldı (15 Ara 2026).

---

## 1. Ekran açılmıyor: "SPI host already in use"

**Belirti:** Açılış ekranı çıkmıyor, logda `splash hatasi: SPI host already in use`.

**Sebep:** ESP32'de iki kullanılabilir donanım SPI birimi var (HSPI ve VSPI).
Ekran `SPI(1)` = HSPI kullanıyor. SD kart `machine.SDCard(slot=3)` ile
bağlanıyordu; MicroPython v1.28'de bu da **aynı** birimi istiyor. Hangisi önce
açılırsa öbürü hata alıyor: önce SD bağlanınca ekran "SPI host already in use",
önce ekran açılınca SD `ESP_ERR_INVALID_STATE`.

**Çözüm:** SD kart artık `sdcard.py` sürücüsüyle **`SPI(2)` = VSPI** üzerinden
bağlanıyor (`boards/cyd/cyd.py` → `mount_sd`). Ekran ve SD ayrı birimlerde,
ikisi aynı anda sürekli açık; sırayla kullanma yok.

**Doğrulama:** Ekran açıkken SD bağlandı, 40 proje okundu, ekrana çizildi.

---

## 2. İki projeyi aynı anda başlatınca "dosya yok"

**Belirti:** Panelden iki projeye arka arkaya basınca ikincisi `dosya yok` hatası
veriyor; bazen panel bir süre cevapsız kalıyor.

**Sebep:** `sdcard.py`'nin blok okuma/yazma fonksiyonlarında kilit yoktu. Thread
modundaki proje kendi dosyasını SD'den okurken sunucu da SD'ye `os.stat` yapınca
iki SPI işlemi yarıda iç içe geçiyor, sürücü `OSError(5)` (EIO) veriyor; sunucu
bunu "dosya yok" diye gösteriyor.

**Çözüm:** `readblocks` / `writeblocks` bir kilitle sırayla çalışıyor
(`boards/cyd/sdcard.py`). Thread'siz kartta kilit yok (gerek de yok).

**Doğrulama:** İki proje thread modunda aynı anda 5 tur başlatıldı: 10/10 başarılı.

---

## 3. Dokunmatik yanlış yere basıyor

**Belirti:** Sol üste basınca sağ alt algılanıyor; düzeltilince bu sefer
"Ayarlar"a basınca "Ağ" ya da "Sistem" açılıyor; dikey yönde köşeler çaprazdakine
gidiyor.

**Sebep:** Üç ayrı şey üst üste:
1. Panelin X'i ekranın dikey eksenini, Y'si yatayını okuyor (**eksenler yer
   değiştirmiş**).
2. İki eksen de **ters**.
3. Dokunmatik sürücüsünün dönüş tablosu, bu karta göre ölçülmüş ekran tablosuyla
   uyuşmuyor: **dönüş 1 ile 3 ters eşleniyor**.

Sol üst / sağ alt köşe testi 1. maddeyi göstermez: köşegen üzerindeki noktalar
eksenler yer değiştirse de aynı yere düşer. Bu yüzden ilk düzeltme yetmedi.

**Çözüm:** `cyd.touch()` → `swap_xy=True, invert_x=True, invert_y=True` ve
ekran yönü → dokunmatik yönü tablosu `_DOKUNMA_YON = (0, 3, 2, 1)`.
Başka bir CYD sürümünde kayarsa `config.json`: `dokunma_degis`,
`dokunma_ters_x`, `dokunma_ters_y`.

**Doğrulama:** 4 ekran yönünün her birinde 4 köşe hedefi (16 nokta), sapma
çoğunlukla 10 px altında, en fazla 15 px.

---

## 4. Ekran kabuğu çok RAM yiyor

**Belirti:** Kabuk açıkken Python heap'inin 96 KB'ının yalnızca 37.6 KB'ı boş;
ilk denemede `memory allocation failed` ile kabuk hiç açılmadı.

**Sebep:** Firmware'e gömülü (frozen) modülün kodu flash'tan çalışır, heap
yemez. Dosya sistemine konan `.py` / `.mpy` kopyası ise gömülü olanın önüne
geçer ve kodu RAM'e yüklenir. Modül başına ölçülen maliyet (dosya sisteminden):
`ili9341` 5.5 KB, `cyd` 7.2 KB, `server` 9.4 KB, `kabuk` 17.7 KB.

**Çözüm:** Firmware'i yeniden derleyip modülleri gömmek
(`tools/frozen_esp32_build.py`, `boards/cyd/*.py` hepsini alır), sonra dosya
sistemindeki kopyaları silmek.

**Doğrulama:** Gömülü firmware'de çalışan sistemde 66.0 KB boş; kabuğun kendi
maliyeti ~7 KB.

---

## 5. WiFi bağlanmıyor: `durum=210`

**Belirti:** `wifi denemesi 1 basarisiz, durum=210`, kart AP moduna düşüyor.

**Sebep:** ESP-IDF'te 210 = "uyumlu güvenlikte erişim noktası yok". Ağ yakındaydı
(-48 dBm, WPA2) ama `config.json`'da **şifre boştu**; kart şifresiz bağlanmaya
çalışıyordu.

**Çözüm:** Şifreyi panelden (Ayarlar → WiFi) ya da seri porttan yazmak. Kodda
değişiklik gerekmedi.

**Doğrulama:** `ag: sta  ip: 192.168.0.217`.

---

## 6. Işık sensörü hep 0 okuyor (otomatik parlaklık)

**Belirti:** `cyd.light()` oda ışığında da fenerle de 0; kapatınca ancak 30-80.

**Sebep:** ADC'nin 11 dB ayarı ~150 mV altını okuyamıyor; CYD'nin LDR devresi oda
ışığında bu bölgede kalıyor.

**Çözüm:** `cyd.isik_mv()`: 0 dB ayarıyla, kalibre milivolt okur, sonra 11 dB'ye
geri döner (`cyd.light()` kullanan projeler etkilenmez). Kabuk eşikleri:
**80 mV ve altı → %100, 125 mV ve üstü → %15**, arası doğrusal; saniyede bir
ölçüm, yumuşak geçiş.

**Doğrulama:** Oda ışığı 75 mV, parmakla kapalı ~135 mV. Sınır: sensör oda
ışığıyla feneri ayırt edemiyor (ikisi de 75 mV), yalnız karanlık/aydınlık farkını
görüyor.

---

## 7. Kabuk dikey ekranda çöküyor

**Belirti:** `ekran kabugu kapatildi: ValueError: bytes value out of range`.

**Sebep:** 2x büyüklükte ortalanan bir yazı 240 px genişliğe sığmadı, x negatif
oldu; sürücü negatif koordinatı bayta çeviremedi.

**Çözüm:** Ortalanan yazı sığmazsa küçülür, x asla negatif olmaz; sürücü ekran
dışındaki harfleri atlar; kabuk bir hatada kapanmak yerine loga yazıp ana ekrana
döner (üst üste 3 hatada kapanır).

**Doğrulama:** Simülatörde 4 yönde 12.000 rastgele dokunma, hata yok.

---

## 8. Kilitlenen açılış projesi paneli öldürüyor

**Belirti:** Açılışta çalışan (★) bir proje kilitlenirse ya da kartı resetlerse
panel bir daha gelmiyor; yeniden kurulum gerekiyor. Özellikle ★'lı solo projede.

**Çözüm (güvenli açılış):**
- Açılışta ekranda "atlamak için BOOT tuşuna bas" yazarken (2 sn) BOOT'a bas.
- Solo modda proje çalışırken BOOT'a bas → kart panelle yeniden açılır.
- Üst üste 3 açılış 20 sn sağlıklı çalışamazsa kart kendiliğinden güvenli açılır
  (sayaç RTC belleğinde, flash'ı aşındırmaz).

Ayrıca açılış kuralları: solo proje açılışta tek başına çalışır; açılışta en
fazla 2 thread projesi (CYD). Panel ve ekran ihlalde ne yapılacağını sorar.

**Doğrulama:** Simülatörde 7 açılış senaryosu ve 9 kural testi geçti.

---

## 9. TLS panel açıkken bağlanamıyor (ENOMEM)

**Belirti:** Panel, kabuk ve bir normal proje çalışırken TLS bağlantısı
`OSError: [Errno 12] ENOMEM` veriyor; panel durdurulup REPL'den denenince çalışıyor.

**Sebep:** Dahili DRAM 35 KB boş ama **en büyük parça 14 KB**; mbedTLS'in sabit
16 KB'lık gelen kayıt tamponu tek parça ayrılamıyor. Ayrıca saat 2000'de
kaldığı için sertifika doğrulaması da başarısız olurdu.

**Çözüm:** Firmware'de mbedTLS **dinamik tampon** (`CONFIG_MBEDTLS_DYNAMIC_BUFFER`,
`DYNAMIC_FREE_CONFIG_DATA`, `DYNAMIC_FREE_CA_CERT`); bu ayar DTLS'in kapalı
olmasını ister (`CONFIG_MBEDTLS_SSL_PROTO_DTLS=n`, projede kullanan yok). Gelen
tampon üst sınırı 16 KB kaldı: büyük kayıt gönderen HTTPS sunucuları bozulmaz.
`netmgr` WiFi'den sonra saati NTP ile ayarlar.

**Doğrulama:** Panel + kabuk açıkken TLS'li MQTT bağlantısı ~5 KB DRAM tuttu
(önce ~29 KB ve bağlanamıyordu), 10 dk kopmadı, broker yeniden başlayınca döndü.

## 10. Yeniden başlatmadan sonra kart ağdan düşüyor (çözüldü)

**Belirti:** Flash ya da `tools/bootlog.py` ile yeniden başlatmadan sonra
(3 denemede 1-2) panel açılmıyor, ping yok, AP moduna da düşmemiş. Kendiliğinden
düzelmiyor.

**Sebep:** Seri port yüzünden değilmiş. Evde aynı ağ adını yayınlayan 3 erişim
noktası var; kart açılışta ilk bulduğuna bağlanıyordu. Uzaktaki tekrarlayıcıya
(-67 dBm, kanal 11) düşünce WiFi "bağlı" görünüyor, IP alınıyor ama trafik
geçmiyordu (NTP -202, DNS yok). Bunu bulmak için ağ olaylarını zaman damgasıyla
flash'a hemen yazan bir günlük (`/logs/ag.log`) eklendi; kart sonradan
açıldığında o anki durum okunabildi.

**Çözüm:** `netmgr` bağlanmadan önce tarayıp en güçlü erişim noktasına (BSSID)
bağlanıyor. WiFi bekçisi 5 sn'de bir bakıyor: kopunca yeniden bağlanıyor, bağlı
görünüp NTP/DNS üst üste 3 kez başarısız olursa o noktayı kötü sayıp bir
sonrakine geçiyor. Doğrulama: art arda 6 yeniden başlatmada 6'sında da panel
açıldı, hepsinde en güçlü noktaya bağlandı.

---

## Donanım ve geliştirme ortamı

- **USB sürekli kopuyor** (`device not accepting address, error -71`): CH340
  çipinin beslemesi bir anlığına düşüyor. **Kart açıkken SD kart takmak** anlık
  akım çekip USB'yi koparabiliyor; kartı takıp çıkarırken gücü kes. Zayıf bir
  USB kablosu ya da port da aynı belirtiyi verir.
- **SD kart bulunamıyor** (`no SD card`): kart yuvaya tam oturmamış. Ayar `sd`
  iken kart yoksa projeler dahili flash'a düşer ve 0 proje görünür; dosyalar SD'de
  durur, kayıp değil.
- **Seri port izni her takışta gidiyor** (Linux): kullanıcı `uucp` grubunda değil.
  Kalıcı çözüm udev kuralı; dosya numarası **73'ten küçük olmalı** (yoksa
  `uaccess` etiketi geç işlenir):
  ```bash
  echo 'SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-cyd.rules
  sudo udevadm control --reload && sudo udevadm trigger --action=add --subsystem-match=tty
  ```
- **Flash için tuşa basmak gerekmiyor:** esptool'un otomatik reset'i bu kartı
  yükleme moduna sokuyor:
  `esptool --before default-reset --after hard-reset write-flash -z 0x1000 <bin>`.
  Dosya sistemi (projeler, `config.json`, loglar) korunur.
