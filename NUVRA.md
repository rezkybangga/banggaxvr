# Uji coba BanggaXVR pada host bersama

Cabang ini ditujukan untuk uji terbatas di Linux dengan Docker Compose. Mulai dengan satu NVR resmi dan empat kanal. Rekaman tetap di NVR. Gunakan database baru dan jangan memasang volume milik layanan lain. Cabang ini memakai SQLite, hash kata sandi, dan login lokal. Skema dan kredensial versi lama tidak dimigrasikan. Login Google, penelusuran NAS, dan perpindahan otomatis ke alamat kamera lain dinonaktifkan.

## Instalasi di host yang ditunjuk

Periksa dahulu ketersediaan port 18081 serta nama proyek Compose banggaxvr-pilot. Pilih direktori baru. Contoh berikut untuk shell Linux dengan Git, OpenSSL dan Docker Compose.

```sh
git clone --branch deploy/nuvra --single-branch https://github.com/rezkybangga/banggaxvr.git banggaxvr-pilot
cd banggaxvr-pilot
umask 077
( set -C; printf 'XVR_SECRET_KEY=%s\nXVR_PORT=18081\n' "$(openssl rand -hex 32)" > .env )
docker compose config --quiet
docker compose build
docker compose run --rm web flask --app app init-admin
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:18081/login >/dev/null
```

Saat port lokal sudah digunakan, ubah XVR_PORT di .env sebelum menjalankan layanan. Perintah init-admin hanya berlaku pada database kosong. Simpan .env di host, di luar Git. Pemeriksaan saat build menggunakan database sementara dan empat kanal simulasi. Gunakan HTTPS untuk login karena cookie sesi ditandai Secure.

## Akses dan batas uji

- Gunakan nama host baru dengan persetujuan pengelola. Biarkan rute aplikasi lama utuh. Listener dibatasi ke loopback host. Alamat 127.0.0.1:18081 hanya berlaku untuk proksi yang berjalan langsung di host yang sama. Untuk proksi dalam kontainer, gunakan jaringan Docker privat khusus dengan alias unik untuk layanan ini.
- Utamakan HTTPS internal melalui jaringan kampus atau VPN yang disetujui. Untuk Cloudflare, gunakan rute privat untuk tayangan CCTV. Sebelum membuat rute publik, tinjau kebijakan video dan izin kampus, buat kebijakan Access terbatas dengan MFA, aktifkan validasi token Protect with Access, dan matikan cache. UI dan video berada di layanan yang sama. Jangan memublikasikan seluruh layanan untuk menampilkan dashboard saja.
- [Panduan Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) dan [kebijakan video](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/delivering-videos-with-cloudflare/).
- Pastikan pengelola jaringan mengonfirmasi rute dari host ke NVR serta akun baca khusus. Akses aplikasi ponsel vendor dapat melalui cloud. Gunakan daftar NVR yang diberikan pengelola. Batasi koneksi keluar ke perangkat yang disetujui. Jangan hubungkan akun pribadi atau membuka port NVR ke internet.
- Pilih Kamera & NVR, Tambah NVR / DVR, masukkan data resmi dan biarkan perekaman pusat nonaktif. Cek empat gambar, beban CPU, trafik, jeda, dan pemulihan setelah koneksi terputus. Status terhenti saat kanal tidak ditonton bukan bukti perangkat mati.
- Database memuat alamat stream dan kredensial NVR yang dapat dibaca admin. Lindungi volume dan cadangan dengan enkripsi disk serta pembatasan akses. Hak akses per fakultas belum tersedia sehingga akun uji hanya untuk tim pusat yang berwenang.
- Satu worker Gunicorn dan 24 thread melayani sesi MJPEG. Jangan menyamakan jumlah kanal terdaftar dengan tayangan simultan. Sebelum perluasan, uji beban dan rancang distribusi stream bersama, batas akses per fakultas, audit, serta penyimpanan rahasia terkelola.

## Menghentikan uji

Jalankan `docker compose down` di direktori proyek ini. Volume tetap tersimpan. Hapus hanya rute uji di proksi apabila dibuat. Biarkan rute dan volume layanan lain tetap utuh.

## NVR SPC

Pada menu Kamera & NVR, pilih Tambah NVR / DVR lalu SPC dan tentukan Grup CCTV. Untuk SPC yang sudah menyimpan Cloud ID, pilih **Hubungkan ONVIF** di baris perangkat. Data P2P tetap tersimpan secara lokal tanpa perlu diisi ulang. Aplikasi belum melakukan autentikasi atau streaming melalui P2P vendor. Perubahan grup dari tabel berlaku untuk seluruh kanal perangkat.

Saat tabel dibuka, server memeriksa koneksi ONVIF sekitar 45 detik sekali untuk perangkat yang ditautkan dengan versi ini. Status Live memerlukan gambar baru dari FFmpeg dalam enam detik terakhir. Pastikan FFmpeg tersedia bagi proses aplikasi. Pilih **Buka Viewer** untuk menampilkan daftar kanal NVR. Klik satu kamera untuk memulai tayangan atau pilih tata letak dan **Isi grid** untuk membuka beberapa kamera sekaligus. Mengganti grup mengosongkan grid. Mengubah tata letak tidak membuka kamera tambahan.

Viewer mengambil pratinjau JPEG selebar maksimal 640 piksel hingga 4 kali per detik untuk 1-4 kamera dan 2 kali per detik jika lebih banyak. Tab tersembunyi dan tayangan yang dijeda berhenti meminta gambar. Setelah sekitar 12 detik tanpa penonton, FFmpeg untuk kanal yang tidak direkam akan berhenti. Perekaman 24/7 tetap aktif. Pakai satu worker Gunicorn agar semua pengguna berbagi proses FFmpeg yang sama per kanal. Setiap kanal aktif memakai proses FFmpeg sendiri.

Sebelum memperbarui versi lama, tutup semua tab pemantauan dan tunggu hingga pratinjau berhenti. Ukur beban dengan `ps -u cctv -C ffmpeg -o pid,comm,pcpu,rss` dan filter kolom nama proses ke ffmpeg. Hindari menyalin argumen proses karena dapat berisi kredensial RTSP.

Gunakan IP privat dan akun baca NVR. ONVIF menggunakan port layanan perangkat dan mengambil sumber video sesuai urutan profil NVR. Uji satu kanal dahulu. Pada RTSP manual gunakan port RTSP dan path persis dari manual perangkat dengan penanda `{ch}` mulai dari 1. Sub-stream kosong memakai stream utama. Pendaftaran RTSP tidak membuktikan kamera sudah tersambung.

Pasang dependensi dari requirements.txt sebelum memuat ulang aplikasi. Database baru maupun yang sudah ada mendapatkan tabel tambahan melalui db.create_all saat aplikasi dimulai. Kunci untuk data SPC dibuat di `instance/spc.key`. Lindungi dan cadangkan terpisah dari database. Jangan unggah berkas ini ke GitHub. Jangan jalankan uji dengan data produksi.
