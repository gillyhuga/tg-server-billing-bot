# Telegram Server & Cloud Billing Monitor Bot

Bot Telegram ringan berbasis Python (`venv` + `systemd`, konsumsi RAM ~40 MB — cocok untuk GCP `e2-micro` 1 GB RAM) untuk:
- Memantau metrik server (**CPU, RAM, Swap, Disk, Network, Load Average, Uptime, Top Processes**)
- Auto-alert saat CPU / RAM / Disk melewati batas threshold
- Memantau estimasi tagihan **Google Cloud (GCP)** via BigQuery Billing Export (termasuk potongan Credits / Free Tier)
- Siap diperluas ke **Oracle Cloud (OCI)** via OCI Usage API

## Struktur Proyek (Modular)

```text
.
├── bot.py                  # Entry point aplikasi
├── config.py               # Loader konfigurasi dari .env
├── handlers/
│   ├── auth.py             # Whitelist Telegram Admin ID
│   ├── commands.py         # Handler /start, /help, /status, /top, /billing
│   └── alerts.py           # Background job alert CPU/RAM/Disk
├── providers/
│   ├── base.py             # Interface BillingProvider & formatter HTML
│   ├── server.py           # Kolektor metrik server (psutil)
│   ├── gcp_billing.py      # Provider billing GCP (BigQuery)
│   └── oci_billing.py      # Provider billing OCI (Usage API)
├── install.sh              # Installer otomatis (venv + .env + systemd)
├── update.sh               # Updater otomatis (git pull + pip + restart)
└── requirements.txt
```

## Instalasi Cepat (1 Baris)

Siapkan **Token Bot** dari `@BotFather` dan **Admin ID** dari `@userinfobot`, lalu pilih salah satu metode di terminal SSH VM:

### Opsi A — Via Docker (Direkomendasikan jika sudah pakai Docker)

```bash
git clone https://github.com/gillyhuga/tg-server-billing-bot.git ~/tg-monitor && bash ~/tg-monitor/install-docker.sh
```

> Container menggunakan `pid: host`, `network_mode: host`, dan mount `/:/host:ro` agar metrik VM host terbaca akurat. File key GCP/OCI ditaruh di folder `~/tg-monitor/secrets/`.

### Opsi B — Native Python (`venv` + `systemd`, paling hemat RAM)

```bash
git clone https://github.com/gillyhuga/tg-server-billing-bot.git ~/tg-monitor && bash ~/tg-monitor/install.sh
```

## Perintah Bot di Telegram

- `/start` atau `/help` — Daftar perintah
- `/status` — Cek CPU, RAM, Swap, Disk, Network, Load, dan Uptime
- `/top` — Cek 5 proses pemakan RAM terbesar
- `/billing` — Cek estimasi tagihan bulan ini (GCP & OCI)
- `/security` — Cek status keamanan, whitelist, dan daftar IP yang diblokir (beserta asal/sumber)
- `/block <IP> [alasan]` — Blokir IP manual via `iptables`
- `/unblock <IP>` — Buka blokir IP
- `/whitelist <IP>` — Masukkan IP ke whitelist agar tidak pernah terblokir otomatis

### Proteksi Keamanan Otomatis
- **Auto-Block Spam / Brute-Force SSH:** Memantau `/var/log/auth.log`. Jika satu IP gagal login ≥ 5 kali dalam 5 menit, bot otomatis memblokir IP tersebut di firewall host (`iptables DROP`) dan mengirim notifikasi Telegram lengkap dengan **IP, lokasi/ISP asal, target user, dan sumber log**.
- **Notifikasi Login SSH (Deteksi Pembobolan):** Setiap ada login SSH yang berhasil (`Accepted password/publickey`), bot langsung mengirim notifikasi ke Telegram lengkap dengan IP, asal lokasi/ISP, dan perintah cepat `/block <IP>` jika bukan kamu.
- **Notif Akses Bot Tidak Sah:** Jika akun Telegram lain mencoba mengakses bot, admin langsung mendapat notifikasi.

## Mengaktifkan Billing Google Cloud (GCP)

1. Di **GCP Console** → **Billing** → **Billing export** → aktifkan **Standard usage cost** ke BigQuery (misal dataset `billing_export`).
2. Buat **Service Account** dengan role `BigQuery Data Viewer` dan `BigQuery Job User`, lalu unduh JSON key-nya.
3. Simpan file JSON key tersebut ke `~/tg-monitor/gcp-key.json` lalu kunci izinnya:
   ```bash
   chmod 600 ~/tg-monitor/gcp-key.json
   ```
4. Edit `~/tg-monitor/.env`:
   ```env
   GCP_ENABLED=true
   GCP_BILLING_TABLE=PROJECT_ID.billing_export.gcp_billing_export_v1_XXXXXX
   ```
5. Restart bot:
   ```bash
   sudo systemctl restart tg-monitor
   ```

## Mengaktifkan Billing Oracle Cloud (OCI) Nantinya

1. Buat API Key di **OCI Console** → **My Profile** → **API Keys**, lalu simpan konfigurasinya di `~/.oci/config`.
2. Pastikan user/group OCI memiliki policy:
   ```text
   Allow group <nama-group> to read usage-reports in tenancy
   ```
3. Install SDK OCI di `venv`:
   ```bash
   ~/tg-monitor/venv/bin/pip install oci
   ```
4. Edit `~/tg-monitor/.env` dan set `OCI_ENABLED=true`, lalu restart:
   ```bash
   sudo systemctl restart tg-monitor
   ```

## Maintenance

- **Lihat log live:** `sudo journalctl -u tg-monitor -f`
- **Restart bot:** `sudo systemctl restart tg-monitor`
- **Update kode dari GitHub:** `bash ~/tg-monitor/update.sh`
