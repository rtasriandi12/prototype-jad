# Prototipe AI Agent RAG Layanan Kenaikan Jabatan Akademik Dosen

Prototipe ini berisi tiga konfigurasi untuk eksperimen tesis:

- **Konfigurasi A** – Gemini tanpa RAG (pembanding)
- **Konfigurasi B** – Gemini + RAG (chatbot konsultasi berbasis dokumen regulasi)
- **Konfigurasi C** – Gemini + RAG + Tool Calling + Eligibility Checker (metode usulan, lihat bagian F)

---

## Struktur folder

```
prototype-jad/
├── data/
│   ├── raw/             <- letakkan PDF/DOCX regulasi di sini
│   ├── processed/       <- hasil ekstraksi (Markdown) yang Anda periksa dan rapikan
│   ├── dataset.xlsx     <- dataset pengujian (tab B_Pertanyaan & C_Profil)
│   └── aturan_jad.json  <- ambang syarat per jenjang untuk Eligibility Checker
├── src/
│   ├── config.py         pengaturan dari file .env
│   ├── llm.py            semua panggilan ke Gemini (LLM dan embedding)
│   ├── ekstraksi.py      PDF/DOCX -> Markdown (paragraf, tabel, nomor halaman)
│   ├── chunking.py       pemecahan per BAB/Bagian/Pasal + metadata
│   ├── indeks_vektor.py  penyimpanan dan pencarian vektor (NumPy)
│   ├── ingest.py         perintah: ekstrak, pratinjau, indeks
│   ├── rag.py            chatbot: interaktif, satu pertanyaan, mode uji
│   ├── checker.py        Eligibility Checker berbasis aturan
│   ├── agent.py          agen dengan tool calling (Konfigurasi C)
│   └── cek_koneksi.py    uji API key dan model
├── index/                (dibuat otomatis) indeks vektor
├── hasil/                (dibuat otomatis) hasil uji dan log tanya jawab
├── app.py                antarmuka web (Streamlit)
├── deploy/               skrip & panduan pemasangan di server
├── .env.example
└── requirements.txt
```

---

## A. Persiapan (cukup sekali)

1. **Pasang Python 3.10 atau lebih baru** dari python.org. Di Windows, centang
   **"Add python.exe to PATH"** saat instalasi.

2. **Buka terminal di folder `prototype-jad`.** Di Windows: buka folder di File Explorer,
   klik kanan di area kosong, pilih **Open in Terminal**.

3. **Buat dan aktifkan virtual environment.**

   Windows:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   ```
   macOS/Linux:
   ```
   python3 -m venv .venv
   source .venv/bin/activate
   ```
   Jika PowerShell menolak menjalankan skrip aktivasi, jalankan sekali
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, atau pakai Command Prompt.

4. **Pasang library:**
   ```
   pip install -r requirements.txt
   ```

5. **Isi API key.** Salin `.env.example` menjadi `.env`
   (Windows: `copy .env.example .env`, macOS/Linux: `cp .env.example .env`),
   lalu buka `.env` dan isi `GEMINI_API_KEY`. API key dibuat di
   https://aistudio.google.com/apikey

> **Penting tentang data.** Pada paket gratis Gemini API, Google dapat memakai isi
> permintaan untuk meningkatkan produknya. Kirim hanya dokumen publik (regulasi) dan
> data fiktif. Jangan kirim data pribadi dosen.

Setiap kali membuka terminal baru, aktifkan lagi virtual environment (langkah 3, baris kedua).

---

## B. Urutan kerja

### Langkah 1 – Cek koneksi
```
python src/cek_koneksi.py
```
Perintah ini menguji model LLM dan model embedding. Kalau gagal, pesan error akan menjelaskan
penyebabnya (API key salah, nama model berubah, atau kuota habis).

### Langkah 2 – Ekstrak dokumen
Letakkan dokumen di `data/raw/`. Mulai dari satu dokumen dulu, misalnya Juknis
Kepmendiktisaintek 39/M/KEP/2026. Lalu jalankan:
```
python src/ingest.py ekstrak
```
Format yang didukung: PDF (berteks, bukan hasil scan), DOCX, TXT, MD.

### Langkah 3 – Periksa dan rapikan hasil ekstraksi (bagian terpenting)
Buka file di `data/processed/` dengan editor teks (Notepad, Notepad++, atau VS Code):

- **Lengkapi metadata di bagian atas file:** `id` (samakan dengan tab A_Korpus, misalnya `D04`),
  `judul`, `jenis`, dan `status` (`berlaku` atau `dicabut`).
- **Cocokkan setiap tabel dengan PDF aslinya.** Tabel ditulis dalam format Markdown
  (`| kolom | kolom |`). Perbaiki sel yang salah atau bergeser.
- Hapus bagian yang tidak perlu, misalnya daftar isi dan halaman tanda tangan.
- Jika ada judul bagian yang tidak terdeteksi, tambahkan `## ` di depannya.
- Jangan hapus baris `<!-- halaman: N -->`. Baris itu dipakai untuk rujukan halaman.

Menjalankan `ekstrak` lagi **tidak** menimpa file yang sudah ada. Pakai `--timpa` hanya kalau
Anda memang ingin mengekstrak ulang. Metadata tetap dipertahankan, tetapi suntingan isi akan hilang.

### Langkah 4 – Pratinjau chunk (tanpa kuota API)
```
python src/ingest.py pratinjau
```
Hasil pemecahan disimpan di `index/pratinjau_chunk.md`. Periksa apakah setiap chunk utuh dan
jalur bagiannya (BAB > Bagian > Pasal) masuk akal.

### Langkah 5 – Buat indeks
```
python src/ingest.py indeks
```
Kalau nanti Anda menyunting dokumen, jalankan lagi perintah ini. Hanya chunk yang berubah yang
dikirim ulang ke API.

### Langkah 6 – Bertanya
```
python src/rag.py                                   # tanya jawab interaktif (Konfigurasi B)
python src/rag.py --tanya "Apa syarat ke Lektor Kepala?"
python src/rag.py --tanpa-rag                       # Konfigurasi A
```
Setiap jawaban menampilkan daftar sumber yang diambil (dokumen, bagian, halaman, skor kemiripan)
dan menandai sumber yang benar-benar dirujuk model.

### Langkah 7 – Uji dengan dataset
```
python src/rag.py --uji --batas 3       # coba 3 pertanyaan dulu
python src/rag.py --uji                 # Konfigurasi B, semua pertanyaan
python src/rag.py --uji --tanpa-rag     # Konfigurasi A, pembanding
```
Pertanyaan dibaca dari tab **B_Pertanyaan** di `data/dataset.xlsx`. Hasilnya berupa file Excel di
folder `hasil/`. Isi kolom berwarna kuning: **Retrieval Tepat?** dan **Jawaban Benar?**.
Tab **Info** mencatat model, parameter, dan waktu uji. Semua tanya jawab juga dicatat di
`hasil/log_tanya_jawab.jsonl`.

---

## C. Pengaturan (file .env)

| Nama | Bawaan | Keterangan |
|---|---|---|
| `GEMINI_API_KEY` | – | Wajib diisi |
| `MODEL_LLM` | `gemini-3.8-flash` | Alternatif lebih hemat kuota: `gemini-3.5-flash-lite` |
| `MODEL_EMBEDDING` | `gemini-embedding-2` | `gemini-embedding-001` juga didukung |
| `EMBED_DIM` | `768` | Pilihan yang disarankan Google: 768, 1536, 3072 |
| `THINKING_LEVEL` | (kosong) | Kosong = bawaan model |
| `TOP_K` | `5` | Jumlah chunk yang diambil per pertanyaan |
| `CHUNK_SIZE` | `1500` | Panjang maksimal chunk (karakter) |
| `CHUNK_OVERLAP` | `200` | Teks yang diulang antar-chunk dalam satu bagian |
| `SERTAKAN_DICABUT` | `false` | `true` = dokumen berstatus dicabut ikut dicari |
| `BATCH_EMBED` | `20` | Jumlah teks per permintaan embedding |
| `JEDA_UJI` | `5` | Jeda (detik) antar-pertanyaan pada mode uji |

Setelah mengganti `MODEL_EMBEDDING`, `EMBED_DIM`, `CHUNK_SIZE`, atau `CHUNK_OVERLAP`, jalankan
ulang `python src/ingest.py indeks`.

---

## D. Masalah umum

| Gejala | Solusi |
|---|---|
| `'python' is not recognized` | Pasang Python dengan opsi *Add to PATH*, atau ganti `python` dengan `py` |
| `ModuleNotFoundError` | Virtual environment belum aktif, atau `pip install -r requirements.txt` belum dijalankan |
| Error kode 404 (model tidak ditemukan) | Nama model sudah berubah. Ganti `MODEL_LLM` / `MODEL_EMBEDDING` sesuai https://ai.google.dev/gemini-api/docs/models |
| Error kode 429 (kuota) | Program otomatis mencoba lagi. Jika tetap gagal, tunggu beberapa saat, naikkan `JEDA_UJI`, pakai `--batas`, atau pakai model Flash-Lite |
| "Indeks dibuat dengan model ..." | Jalankan ulang `python src/ingest.py indeks` |
| Peringatan "kemungkinan hasil scan" | PDF berupa gambar. Lakukan OCR dulu (misalnya buka PDF dengan Google Dokumen dari Google Drive), simpan sebagai DOCX, lalu ekstrak ulang |
| Teks berantakan (misalnya tata letak dua kolom) | Rapikan manual file di `data/processed/` |

---

## E. Catatan untuk bab metodologi

- **Chunking berbasis struktur dokumen:** dokumen dipecah per BAB/Bagian/Paragraf/Pasal dan judul
  bernomor, maksimal `CHUNK_SIZE` karakter dengan overlap. Tabel tidak dipotong di tengah baris,
  dan baris kepala tabel diulang di setiap potongan.
- **Header kontekstual:** saat embedding, setiap chunk diberi judul dokumen dan jalur bagiannya.
- **Pencarian vektor eksak:** cosine similarity terhadap semua chunk, lalu diambil top-k.
  Dokumen berstatus dicabut dikecualikan secara bawaan.
- **Penyimpanan vektor memakai NumPy, bukan ChromaDB:** lebih ringan dipasang, hasilnya eksak, dan
  cukup untuk ratusan sampai ribuan chunk. Bisa diganti FAISS/ChromaDB tanpa mengubah bagian lain.
- **Temperature tidak diatur:** model Gemini generasi terbaru mengabaikan parameter ini. Konsistensi
  dijaga lewat instruksi sistem. Versi model dan waktu uji tercatat otomatis di tab Info. Untuk
  melihat variasi jawaban, ulangi uji 2–3 kali.
- **Perbandingan yang adil:** Konfigurasi A dan B memakai model dan aturan jawaban yang sama. Yang
  berbeda hanya ada atau tidaknya konteks dokumen.
- Simpan versi library yang dipakai: `pip freeze > requirements-lock.txt`.

---

## F. Konfigurasi C: Eligibility Checker dan agen

### F1. Aturan Eligibility Checker
Aturan di `data/aturan_jad.json` disusun dari **Kepmendiktisaintek 39/M/KEP/2026** (bagian D.1, D.2,
D.5, D.10) untuk kenaikan satu jenjang. Syarat yang diperiksa: jenjang asal, BKD 4 semester, pilihan
AK, proporsi AK penelitian, IKD, SKP, masa jabatan / masa kerja dosen tetap, pangkat/golongan (PNS),
pendidikan, sertifikat pendidik dan syarat khusus tambahan (Profesor), serta syarat khusus publikasi
(Tabel 4–6). Uji kompetensi dan evaluasi rekam jejak tidak diperiksa (dinilai dalam proses usulan).
Validasi aturan ini bersama tim PAK. Cek kecocokan dengan dataset:
```
python src/checker.py --uji
python src/checker.py --contoh
```
Hasil yang diharapkan: `Kecocokan: 18/18`.

Format kolom **Publikasi** di tab C_Profil: `jenis; peringkat N atau QN; SJR x / IF x; peran; penanda`,
misalnya `nasional; peringkat 2; pertama; korespondensi` atau
`internasional; Q3; SJR 0.25; pertama; bukan korespondensi; dari tesis`.

### F2. Tanya jawab dengan agen
```
python src/agent.py
```
Agen memutuskan sendiri kapan mencari regulasi (`cari_regulasi`) dan kapan memeriksa kelayakan
(`periksa_kelayakan`). Kalau data dosen belum lengkap, agen bertanya balik. Ketik `baru` untuk
memulai percakapan baru. Setiap alat yang dipanggil ditampilkan di bawah jawaban.

Contoh: "Saya Lektor, mau naik ke Lektor Kepala. Sudah bisa belum?" Agen seharusnya menanyakan
TMT, angka kredit, pendidikan, dan publikasi sebelum memeriksa.

### F3. Pengujian untuk tesis

| Yang diuji | Perintah |
|---|---|
| Pertanyaan konsultasi (tab B_Pertanyaan) | `python src/rag.py --uji --tanpa-rag` (A), `python src/rag.py --uji` (B), `python src/rag.py --uji --agent` (C) |
| Analisis kelayakan (tab C_Profil) | `python src/agent.py --uji-profil --konfigurasi A`, `... --konfigurasi B`, `... --konfigurasi C` |

Pada uji profil, setiap baris C_Profil diubah menjadi pesan dosen. Putusan sistem diambil dari baris
`PUTUSAN:` di jawaban, lalu dibandingkan dengan **Putusan Ahli** (atau Putusan Bantu bila Putusan Ahli
belum diisi). Ringkasan kecocokan ada di tab Info. Kolom **Status Syarat (Checker)** dan
**Alat Dipanggil** menunjukkan apakah agen memanggil alat dengan data yang benar. Ini bahan untuk
metrik ketepatan pemanggilan alat.

Konfigurasi A dan B pada uji profil diizinkan menganalisis kelayakan sendiri dengan format jawaban
yang sama, supaya perbandingannya adil. Pakai `--batas 3` untuk mencoba beberapa skenario dulu.

**Catatan:** penilaian publikasi masih dilakukan agen dari keterangan pengguna (Terpenuhi / Belum /
Perlu verifikasi). Ini bagian yang paling bergantung pada LLM, jadi perhatikan kolom Status Syarat
saat menganalisis kesalahan.

---

## G. Antarmuka web dan penerapan

### G1. Menjalankan di komputer sendiri
Pastikan indeks sudah dibuat (`python src/ingest.py indeks`), lalu:
```
pip install -r requirements.txt
streamlit run app.py
```
Browser akan terbuka di `http://localhost:8501`. Aplikasi memakai agen Konfigurasi C: menjawab
pertanyaan regulasi dengan rujukan, memeriksa kelayakan, dan bertanya balik jika data kurang.

Fitur:
- Contoh pertanyaan, tombol **Percakapan baru**, dan riwayat percakapan per pengguna.
- Panel **Rujukan dan proses** yang menampilkan sumber regulasi dan alat yang dipanggil
  (bisa dimatikan dari sidebar).
- Tombol 👍/👎 di setiap jawaban, tersimpan di `hasil/umpan_balik.jsonl`.
- Semua tanya jawab tercatat di `hasil/log_aplikasi.jsonl`. Ini bisa menjadi data pertanyaan nyata
  untuk penelitian berikutnya.

### G2. Membuka dari komputer lain di jaringan kantor
Jalankan di komputer/server yang akan dijadikan host:
```
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```
Komputer lain di jaringan yang sama membuka `http://ALAMAT-IP-HOST:8501`. Alamat IP host bisa dilihat
dengan perintah `ipconfig` (baris *IPv4 Address*). Saat pertama dijalankan, izinkan Python melewati
Windows Firewall untuk jaringan *Private*.

Untuk membatasi akses, isi `APP_PASSWORD` di file `.env`.

### G3. Memasang di server sendiri (VPS atau server kantor)
Lihat panduan lengkap di `deploy/PANDUAN_SERVER.md`. Singkatnya, di server Ubuntu:
```
sudo bash deploy/pasang_server.sh jad.contoh.ac.id
```

### G4. Hal yang perlu diperhatikan sebelum dipakai untuk layanan nyata
- **Privasi data:** pada paket gratis Gemini API, isi percakapan dapat dipakai Google untuk
  meningkatkan produknya. Selama uji coba, minta pengguna tidak memasukkan data pribadi (NIP, NIK).
  Untuk layanan resmi, pertimbangkan paket berbayar dan izin dari pimpinan/unit TI.
- **Kuota:** paket gratis punya batas permintaan per menit dan per hari. Untuk banyak pengguna
  sekaligus, perlu paket berbayar.
- **Validasi:** pastikan `data/aturan_jad.json` dan dokumen regulasi sudah diperiksa tim PAK sebelum
  aplikasi dibuka untuk dosen.
- **Komputer host** harus tetap menyala dan terminal `streamlit run` tidak ditutup selama aplikasi dipakai.

---

## H. Tahap berikutnya

- `evaluate.py` – rekap metrik otomatis Konfigurasi A/B/C dari file hasil uji (akurasi, uji McNemar)
