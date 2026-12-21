# CYD Studio sanal laboratuvar: Rust (esp-hal 1.x, no_std) derleyici. esp-generate ile uretilmis sablonlar
# ESP32 ve ESP32-C3 icin ornek programla onceden derlenmis; kullanicinin main.rs dosyasi agsiz (--offline),
# artimli derlenir. esp-println UART'a yazar (sanal kartin seri portu). En dusuk cip surumu 0: emulator
# (ve eski kartlar) v0.0 bildirir, esp-hal'in ESP32 varsayilani v3.0 ve onyukleyici uygulamayi reddediyordu.
FROM cyd-rust-esp:1
SHELL ["/bin/bash", "-c"]
RUN . /root/export-esp.sh && espup install --targets esp32,esp32c3 && cp /root/export-esp.sh /opt/export-esp.sh && \
    cargo install espflash esp-generate --locked && rm -rf $CARGO_HOME/registry/cache
COPY ornek.rs /opt/ornek.rs
# sablonlar /w altinda derlenir (cargo mutlak yolu kaydeder); kosarken /w tmpfs, sablon oraya kopyalanir
RUN . /opt/export-esp.sh && mkdir -p /w && cd /w && \
    for c in esp32 esp32c3; do \
      esp-generate -o $c --headless -s sanal && mv sanal $c && cd $c && \
      cargo add esp-println --no-default-features --features $c,uart && \
      echo 'ESP_HAL_CONFIG_MIN_CHIP_REVISION = "0"' >> .cargo/esp-config.toml && \
      if [ $c = esp32 ]; then p="s/{LED}/4/g;s/{BUTON}/23/g"; else p="s/{LED}/4/g;s/{BUTON}/5/g"; fi && \
      sed "$p" /opt/ornek.rs > src/bin/main.rs && cargo build --release && cd /w || exit 1; done && \
    mkdir -p /opt/sablon && mv /w/esp32 /w/esp32c3 /opt/sablon/ && \
    chmod -R a+rwX /opt/sablon $CARGO_HOME $RUSTUP_HOME
COPY derle.sh /usr/local/bin/derle.sh
RUN chmod +x /usr/local/bin/derle.sh
