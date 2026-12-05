# RSI Gunungkidul Admin

## Menyiapkan database MySQL melalui phpMyAdmin

1. Jalankan Apache dan MySQL dari XAMPP, lalu buka <http://localhost/phpmyadmin/>.
2. Buat database bernama `db_backendRSIWeb` dengan collation `utf8mb4_unicode_ci`.
3. Pilih database `db_backendRSIWeb`, buka tab **Import**, pilih file `database.mysql.sql`, lalu tekan **Import/Go**.
4. Di terminal pada folder proyek, pasang dependency dengan `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.
5. Atur kredensial MySQL pada terminal yang sama, lalu jalankan server:

   ```powershell
   $env:RSI_DB_HOST = "127.0.0.1"
   $env:RSI_DB_PORT = "3306"
   $env:RSI_DB_USER = "root"
   $env:RSI_DB_PASSWORD = ""
   $env:RSI_DB_NAME = "db_backendRSIWeb"
   .\.venv\Scripts\python.exe server.py
   ```

6. Browser akan terbuka otomatis ke halaman login di <http://127.0.0.1:8000/>. Jika browser tidak terbuka, buka alamat tersebut manual. Server memastikan semua tabel (termasuk `users` dan `sessions`) tersedia, mengisi lima dokter bawaan satu kali saja, dan membuat user admin pertama.

Jika MySQL memakai password, isi `RSI_DB_PASSWORD` sesuai password lokal. Variabel tersebut hanya berlaku di terminal tempat server dijalankan; jangan simpan password ke source code.

Artikel, dokter, jadwal, reels, dan promo tersimpan di MySQL. Video reels menerima MP4/WebM hingga 16 MB dan banner promo dibatasi 8 MB setelah diproses. Bila upload video besar ditolak MySQL, sesuaikan `max_allowed_packet` MySQL menjadi minimal `32M`.

## Login dan user

Login sekarang diproses server dan dicek ke tabel `users` di MySQL. Password disimpan sebagai hash scrypt, sesi disimpan di tabel `sessions`, dan cookie sesi bersifat HttpOnly.

- Saat server pertama kali jalan dan belum ada user, server membuat user `aisya`. Password-nya diambil dari `RSI_ADMIN_PASSWORD` bila diisi, jika tidak server membuat password acak dan menampilkannya **sekali** di terminal.
- Menambah user baru: `python server.py create-user <username> [role]`
- Mengganti password: `python server.py set-password <username>`
- Semua halaman admin dan semua operasi tambah/ubah/hapus data wajib login. Data publik (GET artikel, dokter, jadwal, reels, promo) tetap terbuka untuk frontend pasien.
- Buka aplikasi lewat `http://127.0.0.1:8000/`, bukan dengan membuka file HTML langsung.
- Variabel opsional: `RSI_SESSION_HOURS` (default 8), `RSI_COOKIE_SECURE=true` (wajib saat memakai HTTPS), `RSI_ALLOWED_ORIGINS` (daftar origin tambahan, pisahkan koma).

## Menghapus data

Artikel, reels, promo dihapus dari tombol **Hapus** di Dashboard. Dokter dihapus dari form **Ubah** di halaman Dokter (jadwalnya ikut terhapus).
