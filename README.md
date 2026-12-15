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

## Menghapus setelah selesai

Di dashboard Vercel: **Project → Settings → Advanced → Delete Project**.
