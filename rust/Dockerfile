# CYD Studio: ESP32 (Xtensa) icin Rust - espup ile Espressif arac zinciri
FROM rust:1-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3 libudev-dev pkg-config && rm -rf /var/lib/apt/lists/*
RUN cargo install espup --locked
RUN espup install --targets esp32 && echo ". /root/export-esp.sh" >> /root/.bashrc
WORKDIR /work
