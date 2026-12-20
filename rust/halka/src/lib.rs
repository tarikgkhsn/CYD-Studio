//! CYD Studio — canlı log için sıkıştırılmış halka tampon.
//!
//! Panelin canlı logu eskiden Python listesinde `(sıra, kaynak, satır)` demetleri olarak
//! tutuluyordu: satır başına ~90 bayt ve her eski satır silinince heap'te çöp. Burada satırlar
//! tek bir sabit bayt alanında (arena) art arda durur; alan dolunca en eski satırlar düşer.
//! Arena'yı çağıran verir (MicroPython nesnesinin kendi tamponu): bu kütüphane bellek ayırmaz.
//!
//! Arena düzeni (küçük uçlu):
//!   0..4   sihir  b"HLK1"
//!   4..8   bas    en eski kaydın veri içindeki yeri
//!   8..12  dolu   kullanılan bayt
//!   12..16 sira   son verilen sıra numarası
//!   16..20 adet   kayıt sayısı
//!   20..   veri   halka: kayıtlar sınırda bölünebilir (okurken birleştirilir)
//! Kayıt: sira u32 | kaynak_uz u8 | metin_uz u16 | kaynak | metin
//!
//! Bütün erişim dilim (slice) üzerinden: taşma ya da yanlış indeks derlemede/çalışmada
//! yakalanır; dış dünyaya açılan tek güvensiz yer işaretçiden dilim kurmaktır.
#![cfg_attr(target_os = "none", no_std)]

const SIHIR: [u8; 4] = *b"HLK1";
const BAS: usize = 20;
const KAYIT_BAS: usize = 7;
/// Kaynak adı en çok bu kadar bayt (proje dosya adı).
pub const KAYNAK_EN: usize = 40;
/// Satır en çok bu kadar bayt; uzunu UTF-8 karakter sınırında kısaltılır.
pub const METIN_EN: usize = 320;

fn u32_oku(a: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([a[i], a[i + 1], a[i + 2], a[i + 3]])
}
fn u32_yaz(a: &mut [u8], i: usize, v: u32) {
    a[i..i + 4].copy_from_slice(&v.to_le_bytes());
}

/// UTF-8 karakterini bölmeden en çok `n` bayta kısalt.
fn kisalt(s: &[u8], n: usize) -> &[u8] {
    if s.len() <= n {
        return s;
    }
    let mut k = n;
    while k > 0 && (s[k] & 0xC0) == 0x80 {
        k -= 1;
    }
    &s[..k]
}

pub struct Halka<'a> {
    a: &'a mut [u8],
}

impl<'a> Halka<'a> {
    /// Arena en az başlık + bir tam kayıt kadar olmalı.
    pub fn en_az() -> usize {
        BAS + KAYIT_BAS + KAYNAK_EN + METIN_EN
    }

    pub fn ac(a: &'a mut [u8]) -> Option<Self> {
        if a.len() < Self::en_az() || a.len() > u32::MAX as usize {
            return None;
        }
        let mut h = Halka { a };
        if h.a[0..4] != SIHIR || h.bas() >= h.kap() || h.dolu() > h.kap()
            || (h.adet() as usize).saturating_mul(KAYIT_BAS) > h.dolu() {
            h.sifirla();
        }
        Some(h)
    }

    /// Bütün kayıtları baştan sona yürüyüp tutarlılığı denetle. Arena resetten sonra da
    /// korunan bir bellekte (RTC) durabilir: güç gidip gelince içi rastgele, yarım yazılmış
    /// bir kayıt da olabilir. Açılışta bir kez çağrılır; tutarsızsa arena sıfırlanır.
    pub fn dogrula(&mut self) -> bool {
        let kap = self.kap();
        let mut yer = self.bas();
        let mut toplam = 0usize;
        for _ in 0..self.adet() {
            let (_, ku, mu) = match self.baslik(yer) { Some(x) => x, None => { self.sifirla(); return false; } };
            let n = KAYIT_BAS + ku + mu;
            toplam += n;
            if toplam > self.dolu() {
                self.sifirla();
                return false;
            }
            yer = (yer + n) % kap;
        }
        if toplam != self.dolu() {
            self.sifirla();
            return false;
        }
        true
    }

    /// Kayıt başlığı geçerli mi (bozuk uzunluk okunursa dilim taşmasın).
    fn baslik(&self, yer: usize) -> Option<(u32, usize, usize)> {
        let mut b = [0u8; KAYIT_BAS];
        self.oku_halka(yer, &mut b);
        let ku = b[4] as usize;
        let mu = u16::from_le_bytes([b[5], b[6]]) as usize;
        if ku > KAYNAK_EN || mu > METIN_EN {
            return None;
        }
        Some((u32::from_le_bytes([b[0], b[1], b[2], b[3]]), ku, mu))
    }

    pub fn sifirla(&mut self) {
        // Geçerli bir arenadan geliyorsa sıra korunur (panel kaldığı yerden okur); bozuksa 0.
        let sira = if self.a[0..4] == SIHIR { u32_oku(self.a, 12) } else { 0 };
        self.a[0..4].copy_from_slice(&SIHIR);
        for i in 4..BAS {
            self.a[i] = 0;
        }
        u32_yaz(self.a, 12, sira); // sıra sıfırlanmaz: panel kaldığı yerden okur
    }

    fn kap(&self) -> usize { self.a.len() - BAS }
    fn bas(&self) -> usize { u32_oku(self.a, 4) as usize }
    fn dolu(&self) -> usize { u32_oku(self.a, 8) as usize }
    pub fn sira(&self) -> u32 { u32_oku(self.a, 12) }
    pub fn adet(&self) -> u32 { u32_oku(self.a, 16) }

    /// Veri halkasından (sarmalı) oku.
    fn oku_halka(&self, yer: usize, hedef: &mut [u8]) {
        let kap = self.kap();
        let veri = &self.a[BAS..];
        let ilk = core::cmp::min(hedef.len(), kap - yer);
        hedef[..ilk].copy_from_slice(&veri[yer..yer + ilk]);
        let kalan = hedef.len() - ilk;
        hedef[ilk..].copy_from_slice(&veri[..kalan]);
    }

    fn yaz_halka(&mut self, yer: usize, kaynak: &[u8]) {
        let kap = self.kap();
        let ilk = core::cmp::min(kaynak.len(), kap - yer);
        self.a[BAS + yer..BAS + yer + ilk].copy_from_slice(&kaynak[..ilk]);
        let kalan = kaynak.len() - ilk;
        self.a[BAS..BAS + kalan].copy_from_slice(&kaynak[ilk..]);
    }

    /// Boş arenanın sıra sayacını ayarla (boyut değişince satırlar taşınırken numaralar korunsun).
    /// Arena boş değilse dokunmaz: var olan kayıtların sırası bozulmasın.
    pub fn sira_ata(&mut self, sira: u32) -> bool {
        if self.adet() != 0 {
            return false;
        }
        u32_yaz(self.a, 12, sira);
        true
    }

    /// En eski kaydı düşür.
    fn dusur(&mut self) {
        if self.adet() == 0 {
            return;
        }
        let n = match self.baslik(self.bas()) {
            Some((_, ku, mu)) if KAYIT_BAS + ku + mu <= self.dolu() => KAYIT_BAS + ku + mu,
            _ => { self.sifirla(); return; }       // bozuk: baştan başla, takılma
        };
        let yeni = (self.bas() + n) % self.kap();
        let dolu = self.dolu() - n;
        let adet = self.adet() - 1;
        u32_yaz(self.a, 4, if adet == 0 { 0 } else { yeni as u32 });
        u32_yaz(self.a, 8, dolu as u32);
        u32_yaz(self.a, 16, adet);
    }

    /// Satır ekle, verilen sıra numarasını döndür.
    pub fn ekle(&mut self, kaynak: &[u8], metin: &[u8]) -> u32 {
        let kaynak = kisalt(kaynak, KAYNAK_EN);
        let metin = kisalt(metin, METIN_EN);
        let n = KAYIT_BAS + kaynak.len() + metin.len();
        while self.kap() - self.dolu() < n {
            if self.adet() == 0 { self.sifirla(); break; }
            self.dusur();
        }
        let sira = self.sira().wrapping_add(1);
        let mut b = [0u8; KAYIT_BAS];
        b[..4].copy_from_slice(&sira.to_le_bytes());
        b[4] = kaynak.len() as u8;
        b[5..7].copy_from_slice(&(metin.len() as u16).to_le_bytes());
        let kuyruk = (self.bas() + self.dolu()) % self.kap();
        self.yaz_halka(kuyruk, &b);
        self.yaz_halka((kuyruk + KAYIT_BAS) % self.kap(), kaynak);
        self.yaz_halka((kuyruk + KAYIT_BAS + kaynak.len()) % self.kap(), metin);
        let dolu = self.dolu() + n;
        u32_yaz(self.a, 8, dolu as u32);
        u32_yaz(self.a, 12, sira);
        let adet = self.adet() + 1;
        u32_yaz(self.a, 16, adet);
        sira
    }

    /// `sonra`dan büyük sıralı kayıtları eskiden yeniye gez.
    pub fn gez<F: FnMut(u32, &[u8], &[u8])>(&self, sonra: u32, mut f: F) {
        let mut yer = self.bas();
        let mut tampon = [0u8; KAYIT_BAS + KAYNAK_EN + METIN_EN];
        for _ in 0..self.adet() {
            let (sira, ku, mu) = match self.baslik(yer) { Some(x) => x, None => return };
            let n = KAYIT_BAS + ku + mu;
            // Sıra numarası taşsa da (2^32 satır) doğru karşılaştır
            if sonra == 0 || (sira.wrapping_sub(sonra) as i32) > 0 {
                self.oku_halka(yer, &mut tampon[..n]);
                f(sira, &tampon[KAYIT_BAS..KAYIT_BAS + ku], &tampon[KAYIT_BAS + ku..n]);
            }
            yer = (yer + n) % self.kap();
        }
    }
}

// ---------------------------------------------------------------- C ABI (MicroPython köprüsü)
#[cfg(target_os = "none")]
#[panic_handler]
fn panik(_: &core::panic::PanicInfo) -> ! {
    // Kütüphane panik yapmamalı (her erişim sınırlı); olursa sessizce dur yerine sonsuz döngü:
    // ESP32'nin görev bekçisi kartı yeniden başlatır.
    loop {}
}

unsafe fn dilim<'a>(a: *mut u8, n: usize) -> Option<&'a mut [u8]> {
    if a.is_null() { None } else { Some(core::slice::from_raw_parts_mut(a, n)) }
}
unsafe fn oku<'a>(p: *const u8, n: usize) -> &'a [u8] {
    if p.is_null() || n == 0 { &[] } else { core::slice::from_raw_parts(p, n) }
}

/// Arenayı hazırla (geçersizse sıfırla). 0: tamam, -1: arena küçük.
#[no_mangle]
pub unsafe extern "C" fn halka_ac(a: *mut u8, n: usize) -> i32 {
    // 0: tamam (var olan satırlar korundu ya da boştu), 1: tutarsızdı, sıfırlandı, -1: arena küçük
    match dilim(a, n).and_then(Halka::ac) { Some(mut h) => if h.dogrula() { 0 } else { 1 }, None => -1 }
}

#[no_mangle]
pub unsafe extern "C" fn halka_ekle(a: *mut u8, n: usize, k: *const u8, kn: usize, m: *const u8, mn: usize) -> u32 {
    match dilim(a, n).and_then(Halka::ac) { Some(mut h) => h.ekle(oku(k, kn), oku(m, mn)), None => 0 }
}

#[no_mangle]
pub unsafe extern "C" fn halka_temizle(a: *mut u8, n: usize) {
    if let Some(mut h) = dilim(a, n).and_then(Halka::ac) { h.sifirla(); }
}

/// Son sıra numarası; `adet`e kayıt sayısını yazar.
#[no_mangle]
pub unsafe extern "C" fn halka_durum(a: *mut u8, n: usize, adet: *mut u32) -> u32 {
    match dilim(a, n).and_then(Halka::ac) {
        Some(h) => { if !adet.is_null() { *adet = h.adet(); } h.sira() }
        None => 0,
    }
}

/// Boş arenanın sırasını ata. 0: tamam, -1: arena boş değil ya da geçersiz.
#[no_mangle]
pub unsafe extern "C" fn halka_sira_ata(a: *mut u8, n: usize, sira: u32) -> i32 {
    match dilim(a, n).and_then(Halka::ac) {
        Some(mut h) => if h.sira_ata(sira) { 0 } else { -1 },
        None => -1,
    }
}

pub type Geri = unsafe extern "C" fn(ctx: *mut core::ffi::c_void, sira: u32, k: *const u8, kn: usize, m: *const u8, mn: usize);

/// `sonra`dan yeni kayıtları `geri` ile ver; son sıra numarasını döndür.
#[no_mangle]
pub unsafe extern "C" fn halka_gez(a: *mut u8, n: usize, sonra: u32, geri: Geri, ctx: *mut core::ffi::c_void) -> u32 {
    match dilim(a, n).and_then(Halka::ac) {
        Some(h) => {
            h.gez(sonra, |s, k, m| geri(ctx, s, k.as_ptr(), k.len(), m.as_ptr(), m.len()));
            h.sira()
        }
        None => 0,
    }
}

#[cfg(test)]
mod testler {
    use super::*;
    extern crate std;
    use std::vec::Vec;

    fn hepsi(h: &Halka, sonra: u32) -> Vec<(u32, Vec<u8>, Vec<u8>)> {
        let mut v = Vec::new();
        h.gez(sonra, |s, k, m| v.push((s, k.to_vec(), m.to_vec())));
        v
    }

    #[test]
    fn ekle_oku_sira() {
        let mut a = [0u8; 2048];
        let mut h = Halka::ac(&mut a).unwrap();
        for i in 0..10u32 { h.ekle(b"p.py", std::format!("satir {}", i).as_bytes()); }
        let v = hepsi(&h, 0);
        assert_eq!(v.len(), 10);
        assert_eq!(v[0].0, 1);
        assert_eq!(v[9].2, b"satir 9");
        assert_eq!(hepsi(&h, 7).len(), 3);
    }

    #[test]
    fn dolunca_eskiler_duser_ve_sarmal_dogru() {
        let mut a = [0u8; 600];
        let mut h = Halka::ac(&mut a).unwrap();
        for i in 0..500u32 {
            let m = std::format!("{} {}", i, "x".repeat((i % 37) as usize));
            let s = h.ekle(b"proje.py", m.as_bytes());
            assert_eq!(s, i + 1);
            let v = hepsi(&h, 0);
            assert!(!v.is_empty());
            assert_eq!(v.last().unwrap().2, m.as_bytes());          // en yenisi hep sağlam
            for w in v.windows(2) { assert_eq!(w[1].0, w[0].0 + 1); } // sıra kesintisiz
            assert!(h.dolu() <= h.kap());
        }
    }

    #[test]
    fn utf8_bolunmez_ve_uzun_kisalir() {
        let mut a = [0u8; 1024];
        let mut h = Halka::ac(&mut a).unwrap();
        let uzun = "ğ".repeat(400); // 800 bayt
        h.ekle(b"k", uzun.as_bytes());
        let v = hepsi(&h, 0);
        assert!(v[0].2.len() <= METIN_EN);
        assert!(core::str::from_utf8(&v[0].2).is_ok());
    }

    #[test]
    fn bozuk_baslik_sifirlanir_kucuk_arena_reddedilir() {
        let mut k = [0u8; 50];
        assert!(Halka::ac(&mut k).is_none());
        let mut a = [0xAAu8; 1024];
        let h = Halka::ac(&mut a).unwrap();
        assert_eq!(h.adet(), 0);
        assert!(hepsi(&h, 0).is_empty());
    }

    #[test]
    fn bozuk_icerik_paniklemez_sifirlanir() {
        // RTC'de resetten sonra yarım kalmış ya da rastgele içerik: hiçbir yol panik yapmamalı
        let mut a = [0u8; 2048];
        {
            let mut h = Halka::ac(&mut a).unwrap();
            for i in 0..40u32 { h.ekle(b"p.py", std::format!("satir {}", i).as_bytes()); }
        }
        for tohum in 0..300u32 {
            let mut b = a;
            let mut x = tohum.wrapping_mul(2654435761) | 1;
            for _ in 0..30 {
                x ^= x << 13; x ^= x >> 17; x ^= x << 5;
                let i = 4 + (x as usize % (b.len() - 4));   // başlık dahil her yer bozulabilir
                b[i] = (x >> 8) as u8;
            }
            let mut h = Halka::ac(&mut b).unwrap();
            let _ = hepsi(&h, 0);                // doğrulamadan önce de okuma panik yapmamalı
            let _ = h.dogrula();
            let _ = hepsi(&h, 0);
            for i in 0..50u32 { h.ekle(b"q.py", std::format!("yeni {}", i).as_bytes()); }
            let v = hepsi(&h, 0);
            assert_eq!(v.last().unwrap().2, b"yeni 49");
            assert!(h.dogrula());
        }
    }

    #[test]
    fn sira_ata_yalniz_bos_arenada() {
        let mut a = [0u8; 1024];
        let mut h = Halka::ac(&mut a).unwrap();
        assert!(h.sira_ata(41));
        assert_eq!(h.ekle(b"a", b"x"), 42);
        assert!(!h.sira_ata(7));
        assert_eq!(h.ekle(b"a", b"y"), 43);
    }

    #[test]
    fn temizle_sirayi_korur() {
        let mut a = [0u8; 1024];
        let mut h = Halka::ac(&mut a).unwrap();
        h.ekle(b"a", b"1"); h.ekle(b"a", b"2");
        h.sifirla();
        assert_eq!(h.adet(), 0);
        assert_eq!(h.ekle(b"a", b"3"), 3);
    }
}
