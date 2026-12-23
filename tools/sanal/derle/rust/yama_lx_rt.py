"""xtensa-lx-rt 0.23.0: Reset kodu uc ayri global_asm! blogunda; kutuphane bunlarin arka arkaya dizilecegini
varsayiyor. rustc 1.100 (esp) bloklarin sirasini degistiriyor: Reset 'memw'den sonra bosluga dusuyor, program
hic acilmiyor (gercek kartta da). Bloklar kendi bolumunu soyler ve birbirine 'j' ile baglanir.
Kullanim: yama_lx_rt.py <kutuphanenin klasoru>"""
import sys
p = sys.argv[1] + '/src/lib.rs'
s = open(p).read()


def r(a, b):
    global s
    if s.count(a) != 1:
        sys.exit('yama uymadi (%d kez): %r' % (s.count(a), a[:70]))
    s = s.replace(a, b)


BAS = '.section .rwtext,\\"ax\\",@progbits\\n.p2align 2\\n.global %s\\n%s:'
r('''all static variables have been initialized.
"
);''', '''all static variables have been initialized.
    j cyd_reset_2
"
);''')
r('''cfg_global_asm!(
    #[cfg(XCHAL_HAVE_TIMER0)]
    "wsr.ccompare0 a0",''', '''cfg_global_asm!(
    "%s",
    #[cfg(XCHAL_HAVE_TIMER0)]
    "wsr.ccompare0 a0",''' % (BAS % (('cyd_reset_2',) * 2)))
r('''    "isync",
);

global_asm!(
    "
    l32r   a2, sym_init_start''', '''    "isync",
    "j cyd_reset_3",
);

global_asm!(
    "
    .section .rwtext,\\"ax\\",@progbits
    .p2align 2
    .global cyd_reset_3
cyd_reset_3:
    l32r   a2, sym_init_start''')
open(p, 'w').write(s)
print('xtensa-lx-rt yamalandi')
