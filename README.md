# Uji Blokir YouTube di Vercel

Project kecil untuk mengetahui apakah server Vercel bisa mengambil video dari YouTube, sebelum aplikasi utama (`../youtube-downloader`) dipindahkan ke Vercel.

Uji ini menjalankan 3 langkah dari server:

1. **Ambil info video**: judul dan durasi.
2. **Ambil daftar format**: apakah ada format audio/video yang bisa diunduh.
3. **Unduh 512 KB audio**: memastikan file benar-benar bisa diambil, bukan hanya infonya.

Hasilnya salah satu dari: **LOLOS**, **DIBLOKIR** ("Sign in to confirm you're not a bot" / HTTP 403), **DIBATASI** (HTTP 429), atau **GAGAL** dengan detail error.

## Coba di lokal dulu (opsional)

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt uvicorn
.\.venv\Scripts\python -m uvicorn app:app --port 8010
```

Buka http://localhost:8010 lalu klik **Jalankan uji**. Dari jaringan rumah hasilnya seharusnya **LOLOS**, dan hasil ini jadi pembanding.

## Deploy ke Vercel

Pilih salah satu cara.

### Cara A: Vercel CLI (paling cepat)

```powershell
npx vercel login
```

```powershell
npx vercel --prod
```

Saat ditanya, terima pengaturan default: *Set up and deploy* → **Y**, pilih akun Anda, *Link to existing project* → **N**, nama project bebas (mis. `vercel-yt-test`), *directory* → `./`. Vercel mendeteksi FastAPI dari `requirements.txt` dan `app.py` secara otomatis.

Di akhir, CLI menampilkan URL seperti `https://vercel-yt-test-xxxx.vercel.app`.

### Cara B: lewat GitHub

1. Upload folder ini ke repository GitHub baru. Folder `.venv` tidak ikut karena sudah ada di `.gitignore`.
2. Buka https://vercel.com/new, pilih repository itu, lalu klik **Deploy** tanpa mengubah pengaturan.

## Membaca hasil

Buka URL Vercel Anda, lalu klik **Jalankan uji** beberapa kali, idealnya dengan 2–3 video berbeda. Baris atas halaman harus menunjukkan `JS runtime: deno` dan `Vercel region ...`.

| Hasil | Artinya |
|---|---|
| ✅ ✅ ✅ **LOLOS** | Vercel tidak diblokir (setidaknya saat ini). Aplikasi utama bisa dipindahkan ke Vercel dengan penyesuaian |
| ❌ di langkah 1, "not a bot" | IP Vercel diblokir YouTube. Gunakan server di rumah + Tailscale |
| ✅ ✅ ❌ HTTP 403 | Info bisa diambil, tapi file ditolak. Hasilnya sama: tidak bisa dipakai |
| ❌ di langkah 2, `JS runtime: TIDAK ADA` | Deno tidak terpasang. Masalah setup, bukan blokir. Kirim hasil JSON-nya untuk dicek |

Blokir YouTube bisa berubah dari waktu ke waktu. Kalau hari ini lolos, coba lagi beberapa hari kemudian sebelum memutuskan.

Endpoint JSON langsung: `/api/health` dan `/api/test?url=<link-youtube>`.

## Jika DIBLOKIR: coba dengan login (cookies)

`yt-dlp` bisa memakai cookies dari akun YouTube yang sudah login, sehingga YouTube tidak lagi menganggap server sebagai bot.

### ⚠️ Baca dulu

- **Pakai akun Google cadangan, jangan akun utama.** Akun yang dipakai dari IP server bisa ditandai atau dibatasi oleh Google.
- Cookies setara dengan **akses login**. Jangan di-commit ke Git, jangan dibagikan, dan hapus file-nya dari komputer setelah dimasukkan ke Vercel.
- Cookies bisa kedaluwarsa atau dirotasi YouTube. Hasil uji akan menampilkan peringatan jika cookies perlu diekspor ulang.
- Cookies tidak selalu berhasil. Dari IP data center, YouTube kadang tetap membatasi (HTTP 403/429).

### 1. Ekspor cookies (cara yang dianjurkan dokumentasi yt-dlp)

1. Buka **jendela private/incognito** baru di browser.
2. Login ke YouTube dengan akun cadangan.
3. Di **tab yang sama**, buka `https://www.youtube.com/robots.txt`.
4. Ekspor cookies `youtube.com` ke file `cookies.txt` (format Netscape) memakai ekstensi seperti **Get cookies.txt LOCALLY**. Pastikan ekstensi diizinkan berjalan di mode private.
5. **Tutup jendela private itu tanpa logout.** Kalau browser tetap dipakai, YouTube merotasi cookies dan yang sudah diekspor jadi tidak berlaku.

### 2a. Cara cepat: tempel di halaman uji

Di halaman uji, buka bagian **Login YouTube (cookies)**, lalu tempel isi `cookies.txt` atau klik **Pilih file cookies.txt**. Status di sampingnya harus menunjukkan `login ✓`, lalu klik **Jalankan uji**.

- Cookies hanya dikirim untuk satu kali uji itu. Di server, cookies ditulis ke file sementara dan langsung dihapus setelah uji selesai. Tidak ada yang disimpan.
- **Ingat di browser ini** menyimpan cookies di `localStorage` browser Anda. Gunakan hanya di perangkat pribadi, dan klik **Hapus** setelah selesai.
- Siapa pun yang tahu URL Vercel Anda bisa membuka halaman uji ini, tapi mereka tidak bisa melihat cookies Anda karena cookies tidak disimpan di server.

### 2b. Cara permanen: environment variable di Vercel

Ubah dulu ke base64 supaya baris baru dan tab tidak rusak (di PowerShell, di folder tempat `cookies.txt` berada):

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\cookies.txt")) | Set-Clipboard
```

Lalu di folder project ini:

```powershell
npx vercel env add YT_COOKIES_B64 production
```

Tempel (Ctrl+V) saat diminta nilainya. Cara lain: dashboard Vercel → **Project → Settings → Environment Variables**, nama `YT_COOKIES_B64`, isi dengan hasil base64, environment **Production**.

Deploy ulang supaya variabelnya terbaca:

```powershell
npx vercel --prod
```

Setelah itu **hapus `cookies.txt`** dari komputer.

### 3. Cek

Baris atas halaman uji harus menampilkan `cookies: login ✓`. Jalankan uji lagi. Jika muncul ⚠️ "Cookies sudah tidak valid", ulangi langkah 1–2.

## Variabel lingkungan

| Nama | Fungsi |
|---|---|
| `YT_COOKIES_B64` | Isi `cookies.txt` dalam base64 (dianjurkan) |
| `YT_COOKIES` | Alternatif: isi `cookies.txt` apa adanya |
| `DENO_AUTO_DOWNLOAD` | Default `1`: jika Deno dari pip tidak ditemukan di server, unduh Deno resmi dari GitHub ke `/tmp`. Isi `0` untuk mematikan |

## Menghapus setelah selesai

Jika memakai cookies, setelah selesai uji: hapus environment variable `YT_COOKIES_B64`, lalu logout akun cadangan dari semua perangkat di https://myaccount.google.com/device-activity supaya cookies yang tersimpan tidak bisa dipakai lagi.


Di dashboard Vercel: **Project → Settings → Advanced → Delete Project**.
