"""Tahap 2-3: ekstraksi dokumen, pratinjau chunk, dan pembuatan indeks.

Pemakaian (jalankan dari folder utama proyek):
  python src/ingest.py ekstrak     dokumen di data/raw  ->  Markdown di data/processed
  python src/ingest.py pratinjau   melihat hasil pemecahan chunk (tanpa memanggil API)
  python src/ingest.py indeks      membuat embedding & menyimpan indeks (memanggil API)
"""
from __future__ import annotations

import argparse
import re
import statistics
import sys

import chunking
import ekstraksi
from config import CFG, DATA_PROCESSED, DATA_RAW, INDEX_DIR, ROOT


def _relatif(path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _id_terpakai() -> set[str]:
    terpakai = set()
    for p in DATA_PROCESSED.glob("*.md"):
        meta, _ = chunking.baca_front_matter(p.read_text(encoding="utf-8-sig", errors="replace"))
        if meta.get("id"):
            terpakai.add(meta["id"].upper())
    return terpakai


def _id_berikutnya(terpakai: set[str]) -> str:
    n = 1
    while f"D{n:02d}" in terpakai:
        n += 1
    terpakai.add(f"D{n:02d}")
    return f"D{n:02d}"


def _front_matter(meta: dict) -> str:
    return (
        "---\n"
        "# Lengkapi data dokumen ini. Isi 'status' dengan: berlaku / dicabut\n"
        f"id: {meta['id']}\n"
        f"judul: {meta['judul']}\n"
        f"jenis: {meta['jenis']}\n"
        f"status: {meta['status']}\n"
        f"sumber: {meta['sumber']}\n"
        "---\n\n"
        "<!-- CATATAN: periksa teks ini terhadap dokumen asli, terutama tabel. "
        "Penanda halaman (komentar 'halaman: N') jangan dihapus. -->\n\n"
    )


def perintah_ekstrak(timpa: bool, tanpa_tabel: bool) -> int:
    DATA_RAW.mkdir(parents=True, exist_ok=True)
    DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
    berkas = [p for p in sorted(DATA_RAW.iterdir())
              if p.is_file() and p.suffix.lower() in ekstraksi.FORMAT_DIDUKUNG
              and not p.name.startswith(("_", "~$"))]  # abaikan catatan & file sementara Word
    if not berkas:
        print(f"Belum ada dokumen di {_relatif(DATA_RAW)}. Letakkan file PDF/DOCX regulasi di sana dulu.")
        return 1

    terpakai = _id_terpakai()
    for path in berkas:
        tujuan = DATA_PROCESSED / f"{path.stem}.md"
        meta_lama: dict = {}
        if tujuan.exists():
            if not timpa:
                print(f"- {path.name}: dilewati, {_relatif(tujuan)} sudah ada "
                      "(pakai --timpa untuk mengekstrak ulang; hasil suntingan Anda akan tertimpa).")
                continue
            meta_lama, _ = chunking.baca_front_matter(tujuan.read_text(encoding="utf-8-sig", errors="replace"))

        print(f"- {path.name}: mengekstrak...")
        try:
            teks, info = ekstraksi.ekstrak(path, deteksi_tabel=not tanpa_tabel)
        except Exception as e:
            print(f"  GAGAL: {e}")
            continue

        meta_berkas, teks = chunking.baca_front_matter(teks)  # untuk input .md yang sudah bermetadata
        meta = {
            "id": meta_lama.get("id") or meta_berkas.get("id") or _id_berikutnya(terpakai),
            "judul": meta_lama.get("judul") or meta_berkas.get("judul")
                     or re.sub(r"[_\-]+", " ", path.stem).strip(),
            "jenis": meta_lama.get("jenis") or meta_berkas.get("jenis") or "(isi jenis dokumen)",
            "status": meta_lama.get("status") or meta_berkas.get("status") or "berlaku",
            "sumber": path.name,
        }
        tujuan.write_text(_front_matter(meta) + teks.strip() + "\n", encoding="utf-8")

        rincian = f"{info['karakter']} karakter, {info['tabel']} tabel"
        if info.get("halaman"):
            rincian = f"{info['halaman']} halaman, " + rincian
        if info.get("baris_tepi_dibuang"):
            rincian += f", {info['baris_tepi_dibuang']} baris header/footer dibuang"
        print(f"  OK -> {_relatif(tujuan)} (id {meta['id']}; {rincian})")
        if info.get("kemungkinan_scan"):
            print("  PERINGATAN: teks sangat sedikit. PDF ini kemungkinan hasil scan (gambar) dan perlu OCR dulu.")

    print("\nLangkah berikutnya:")
    print(f"  1. Buka file di {_relatif(DATA_PROCESSED)}, lengkapi judul/jenis/status, cocokkan tabel dengan aslinya.")
    print("  2. Jalankan: python src/ingest.py pratinjau")
    return 0


def _kumpulkan_chunk(cetak_masalah: bool = True):
    dokumen = chunking.muat_dokumen(DATA_PROCESSED)
    if not dokumen:
        print(f"Belum ada dokumen di {_relatif(DATA_PROCESSED)}. Jalankan dulu: python src/ingest.py ekstrak")
        return None, None
    masalah = []
    semua = []
    id_dilihat: dict[str, str] = {}
    for dok in dokumen:
        masalah += chunking.periksa_metadata(dok)
        if dok.id in id_dilihat:
            masalah.append(f"{dok.path.name}: id {dok.id} sama dengan {id_dilihat[dok.id]}")
        id_dilihat[dok.id] = dok.path.name
        semua += chunking.pecah_dokumen(dok, CFG.chunk_size, CFG.chunk_overlap)
    if cetak_masalah and masalah:
        print("Perlu diperiksa:")
        for m in masalah:
            print(f"  - {m}")
    return dokumen, semua


def perintah_pratinjau() -> int:
    dokumen, chunks = _kumpulkan_chunk()
    if dokumen is None:
        return 1
    if not chunks:
        print("Tidak ada chunk yang terbentuk. Periksa isi file di data/processed.")
        return 1
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    keluaran = INDEX_DIR / "pratinjau_chunk.md"
    with open(keluaran, "w", encoding="utf-8") as f:
        f.write(f"# Pratinjau chunk ({len(chunks)} chunk dari {len(dokumen)} dokumen)\n\n")
        for c in chunks:
            f.write(f"## {c.id} | {c.bagian or '(tanpa bagian)'} | hal. {c.halaman or '-'} "
                    f"| {len(c.teks)} karakter\n\n{c.teks}\n\n---\n\n")
    panjang = [len(c.teks) for c in chunks]
    print(f"\nDokumen : {len(dokumen)}")
    for dok in dokumen:
        n = sum(1 for c in chunks if c.doc_id == dok.id)
        print(f"  {dok.id:<6} {n:>4} chunk  {dok.judul}")
    print(f"Chunk   : {len(chunks)} (rata-rata {statistics.mean(panjang):.0f} karakter, "
          f"terpendek {min(panjang)}, terpanjang {max(panjang)})")
    pendek = sum(1 for p in panjang if p < 150)
    if pendek:
        print(f"Catatan : {pendek} chunk sangat pendek (< 150 karakter); cek apakah wajar.")
    print(f"Pratinjau lengkap: {_relatif(keluaran)}")
    print("Jika sudah sesuai, jalankan: python src/ingest.py indeks")
    return 0


def perintah_indeks() -> int:
    import indeks_vektor
    import llm

    dokumen, chunks = _kumpulkan_chunk()
    if dokumen is None:
        return 1
    if not chunks:
        print("Tidak ada chunk yang terbentuk. Periksa isi file di data/processed.")
        return 1
    print(f"Model embedding: {CFG.model_embedding} ({CFG.embed_dim} dimensi)")
    try:
        info = indeks_vektor.bangun(chunks)
    except llm.GeminiError as e:
        print(f"\nGAGAL membuat indeks.\n{e}")
        return 1
    print(f"\nIndeks selesai: {info['jumlah_chunk']} chunk dari {info['jumlah_dokumen']} dokumen "
          f"({info['embedding_baru']} embedding baru).")
    print("Langkah berikutnya: python src/rag.py")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ekstraksi dokumen dan pembuatan indeks RAG layanan JAD.")
    sub = parser.add_subparsers(dest="perintah", required=True)
    p_ekstrak = sub.add_parser("ekstrak", help="ekstrak dokumen di data/raw menjadi Markdown di data/processed")
    p_ekstrak.add_argument("--timpa", action="store_true",
                           help="ekstrak ulang walaupun file .md sudah ada (metadata tetap dipertahankan)")
    p_ekstrak.add_argument("--tanpa-tabel", action="store_true", help="matikan deteksi tabel otomatis pada PDF")
    sub.add_parser("pratinjau", help="tampilkan hasil pemecahan chunk tanpa memanggil API")
    sub.add_parser("indeks", help="buat embedding dan simpan indeks")
    args = parser.parse_args(argv)

    if args.perintah == "ekstrak":
        return perintah_ekstrak(args.timpa, args.tanpa_tabel)
    if args.perintah == "pratinjau":
        return perintah_pratinjau()
    return perintah_indeks()


if __name__ == "__main__":
    sys.exit(main())
