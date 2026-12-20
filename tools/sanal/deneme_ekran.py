# sanal kart denemesi: ekran, LED, isik, ses, olcum
import cyd
d = cyd.display()
d.fill(cyd.BLACK)
i = 0
try:
    while not cyd.should_stop():
        i += 1
        d.text('tur %d' % i, 10, 10, cyd.WHITE, cyd.BLACK, 2)
        d.circle(160, 120, 30, cyd.RED, True)
        cyd.led(i % 2 == 0, False, True)
        print('tur', i, 'isik', cyd.light())
        cyd.kaydet('tur', i)
        if i == 2:
            cyd.beep(880, 50)
        if not cyd.sleep(1):
            break
finally:
    cyd.led_off()
    print('temiz cikis')
