# ornek_mqtt.py - cyd.mqtt ornegi: isik sensorunu yayinla, LED'i uzaktan yak.
#
# Ayri bir import gerekmez; MQTT istemcisi firmware'de. Baglanti TLS'li
# (port 8883). Sunucunun CA sertifikasini CA'ya koyarsan kimligi de dogrulanir;
# koymazsan baglanti sifreli olur ama sunucu kimligi kontrol edilmez.
# Sunucu bilgileri bos birakilirsa config.json'daki mqtt_sunucu, mqtt_kullanici,
# mqtt_sifre kullanilir.
#
# Dene:  mosquitto_sub -t 'cyd/ornek/#'          (yayinlari izle)
#        mosquitto_pub -t cyd/ornek/led -m ac    (LED'i yak; 'kapa' sondurur)
import cyd

SUNUCU = None        # orn. 'mqtt.ornek.com'; None -> config.json
KULLANICI = None
SIFRE = None
CA = None            # sunucunun CA sertifikasi (DER bayt), istege bagli

m = cyd.mqtt(SUNUCU, kullanici=KULLANICI, sifre=SIFRE, ca=CA)


def led_komutu(konu, mesaj):
    acik = mesaj == 'ac'
    cyd.led(g=acik)
    print('LED', 'acik' if acik else 'kapali')
    m.yayinla('cyd/ornek/led/durum', 'acik' if acik else 'kapali', kalici=True)


m.dinle('cyd/ornek/led', led_komutu)

while not cyd.should_stop():
    m.yayinla('cyd/ornek/isik', cyd.light())
    cyd.sleep(5)        # gelen mesajlar bu bekleme sirasinda islenir
