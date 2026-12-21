#![no_std]
#![no_main]

// LED (GPIO{LED}) butona (GPIO{BUTON}) basinca yanar; seri porta yazar.
use esp_hal::clock::CpuClock;
use esp_hal::gpio::{Input, InputConfig, Level, Output, OutputConfig, Pull};
use esp_hal::main;
use esp_hal::time::{Duration, Instant};
use esp_println::println;

#[panic_handler]
fn panic(bilgi: &core::panic::PanicInfo) -> ! {
    println!("panik: {}", bilgi);
    loop {}
}

esp_bootloader_esp_idf::esp_app_desc!();

#[main]
fn main() -> ! {
    let p = esp_hal::init(esp_hal::Config::default().with_cpu_clock(CpuClock::max()));
    let mut led = Output::new(p.GPIO{LED}, Level::Low, OutputConfig::default());
    let buton = Input::new(p.GPIO{BUTON}, InputConfig::default().with_pull(Pull::Up));
    println!("Merhaba, Rust!");
    let mut once = false;
    loop {
        let bas = buton.is_low();
        led.set_level(if bas { Level::High } else { Level::Low });
        if bas != once {
            println!("{}", if bas { "basildi" } else { "birakildi" });
            once = bas;
        }
        let t = Instant::now();
        while t.elapsed() < Duration::from_millis(20) {}
    }
}
