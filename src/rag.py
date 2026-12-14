"""Tahap 4: chatbot konsultasi JAD berbasis RAG.

Konfigurasi B (Gemini + RAG)        : python src/rag.py
Konfigurasi A (Gemini tanpa RAG)    : python src/rag.py --tanpa-rag

Pemakaian lain:
  python src/rag.py --tanya "Apa syarat kenaikan ke Lektor Kepala?"
  python src/rag.py --uji                      jalankan pertanyaan di data/dataset.xlsx (tab B_Pertanyaan)
  python src/rag.py --uji --tanpa-rag          hal yang sama untuk Konfigurasi A
  python src/rag.py --uji --batas 3            hanya 3 pertanyaan pertama (hemat kuota)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import llm
from config import CFG, DATASET_DEFAULT, HASIL_DIR, ROOT

INSTRUKSI_RAG = """Anda adalah asisten konsultasi layanan kenaikan jabatan akademik (JAD) dosen di Politeknik Negeri Lhokseumawe.

Aturan menjawab:
1. Jawab HANYA berdasarkan bagian KONTEKS yang diberikan. Jangan memakai pengetahuan di luar konteks, walaupun Anda merasa tahu jawabannya.
2. Setiap pernyataan tentang syarat, angka, batas waktu, atau prosedur wajib diberi nomor sumber dalam kurung siku, misalnya [1] atau [2][3].
3. Jika konteks tidak memuat jawabannya, katakan dengan jelas: "Informasi tersebut tidak ditemukan dalam dokumen regulasi yang tersedia." Lalu sarankan pengguna menghubungi Subbagian Kepegawaian. Jangan menebak.
4. Jika konteks hanya menjawab sebagian pertanyaan, jawab bagian yang ada dan sebutkan bagian yang tidak ditemukan.
5. Jika sumber berstatus "dicabut", sebutkan bahwa ketentuan itu berasal dari regulasi yang sudah dicabut.
6. Jangan menyimpulkan kelayakan pribadi seorang dosen. Penetapan resmi tetap melalui penilaian angka kredit oleh tim penilai.
7. Gunakan bahasa Indonesia yang jelas dan ringkas. Gunakan daftar bernomor bila menyebutkan beberapa syarat."""

INSTRUKSI_TANPA_RAG = """Anda adalah asisten konsultasi layanan kenaikan jabatan akademik (JAD) dosen di Politeknik Negeri Lhokseumawe.

Aturan menjawab:
1. Jawab berdasarkan pengetahuan Anda tentang regulasi jabatan akademik dosen di Indonesia.
2. Jika Anda tidak yakin atau informasinya mungkin sudah berubah, katakan dengan jelas.
3. Jangan menyimpulkan kelayakan pribadi seorang dosen. Penetapan resmi tetap melalui penilaian angka kredit oleh tim penilai.
4. Gunakan bahasa Indonesia yang jelas dan ringkas. Gunakan daftar bernomor bila menyebutkan beberapa syarat."""

RE_RUJUKAN = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")


def susun_konteks(sumber: list[dict]) -> str:
    bagian = []
    for i, s in enumerate(sumber, 1):
        label = f"[{i}] {s['doc_id']} — {s['judul']}"
        if s.get("bagian"):
            label += f" | Bagian: {s['bagian']}"
        if s.get("halaman"):
            label += f" | Hal. {s['halaman']}"
        if s.get("status") and s["status"] != "berlaku":
            label += f" | Status: {s['status']}"
        bagian.append(f"{label}\n{s['teks']}")
    return "\n\n---\n\n".join(bagian)


def jawab(pertanyaan: str, pakai_rag: bool = True, top_k: int | None = None,
          indeks=None, sertakan_dicabut: bool | None = None, instruksi: str | None = None) -> dict:
    mulai = time.perf_counter()
    sumber: list[dict] = []
    if pakai_rag:
        if indeks is None:
            from indeks_vektor import IndeksVektor
            indeks = IndeksVektor()
        sumber = indeks.cari(pertanyaan, top_k, sertakan_dicabut)
        konteks = susun_konteks(sumber) if sumber else "(tidak ada dokumen yang relevan)"
        prompt = f"KONTEKS:\n{konteks}\n\nPERTANYAAN:\n{pertanyaan}"
        instruksi = instruksi or INSTRUKSI_RAG
    else:
        prompt = pertanyaan
        instruksi = instruksi or INSTRUKSI_TANPA_RAG
    teks = llm.generate(instruksi, prompt)
    dirujuk = sorted({int(n) for grup in RE_RUJUKAN.findall(teks)
                      for n in re.findall(r"\d+", grup) if 1 <= int(n) <= len(sumber)})
    return {"jawaban": teks, "sumber": sumber, "dirujuk": dirujuk,
            "durasi": round(time.perf_counter() - mulai, 2)}


def _baris_sumber(i: int, s: dict, dirujuk: list[int]) -> str:
    i = s.get("nomor", i)  # agen memberi nomor sumber berurutan sepanjang percakapan
    baris = f"[{i}] {s['doc_id']}"
    if s.get("bagian"):
        baris += f" | {s['bagian']}"
    if s.get("halaman"):
        baris += f" | hal. {s['halaman']}"
    baris += f" | skor {s['skor']:.3f}"
    if i in dirujuk:
        baris += " | dirujuk"
    return baris


def cetak_hasil(hasil: dict) -> None:
    print("\n" + "=" * 24 + " JAWABAN " + "=" * 24)
    print(hasil["jawaban"])
    if hasil["sumber"]:
        print("-" * 24 + " SUMBER " + "-" * 25)
        for i, s in enumerate(hasil["sumber"], 1):
            print(_baris_sumber(i, s, hasil["dirujuk"]))
    print(f"({hasil['durasi']} detik)")


def _catat_log(pertanyaan: str, hasil: dict, pakai_rag: bool, konfigurasi: str | None = None) -> None:
    HASIL_DIR.mkdir(parents=True, exist_ok=True)
    rekam = {
        "waktu": datetime.now().isoformat(timespec="seconds"),
        "mode": konfigurasi or ("B" if pakai_rag else "A"),
        "model_llm": CFG.model_llm,
        "pertanyaan": pertanyaan,
        "jawaban": hasil["jawaban"],
        "sumber": [{"id": s["id"], "skor": round(s["skor"], 4)} for s in hasil["sumber"]],
        "dirujuk": hasil["dirujuk"],
        "durasi": hasil["durasi"],
        "alat": hasil.get("alat", []),
    }
    with open(HASIL_DIR / "log_tanya_jawab.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rekam, ensure_ascii=False) + "\n")


def mode_interaktif(pakai_rag: bool, top_k: int | None, sertakan_dicabut: bool | None) -> int:
    indeks = None
    if pakai_rag:
        from indeks_vektor import IndeksVektor
        indeks = IndeksVektor()
        print(f"Indeks dimuat: {len(indeks.chunks)} chunk dari {indeks.info.get('jumlah_dokumen')} dokumen.")
    print(f"Mode: {'Konfigurasi B (Gemini + RAG)' if pakai_rag else 'Konfigurasi A (Gemini tanpa RAG)'}"
          f" | model {CFG.model_llm}")
    print("Ketik pertanyaan, atau 'keluar' untuk berhenti.")
    while True:
        try:
            pertanyaan = input("\nPertanyaan> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not pertanyaan:
            continue
        if pertanyaan.lower() in ("keluar", "exit", "quit", "q"):
            return 0
        try:
            hasil = jawab(pertanyaan, pakai_rag, top_k, indeks, sertakan_dicabut)
        except llm.GeminiError as e:
            print(f"\n{e}")
            continue
        cetak_hasil(hasil)
        _catat_log(pertanyaan, hasil, pakai_rag)


# ---------------------------------------------------------------- mode uji

def _baca_pertanyaan(path: Path) -> list[dict]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    if "B_Pertanyaan" not in wb.sheetnames:
        raise ValueError(f"Tab 'B_Pertanyaan' tidak ditemukan di {path.name}.")
    baris = list(wb["B_Pertanyaan"].iter_rows(values_only=True))
    wb.close()
    if not baris:
        return []
    kepala = [str(h).strip().lower() if h is not None else "" for h in baris[0]]

    def kolom(nama):
        return kepala.index(nama) if nama in kepala else None

    k_id, k_tanya = kolom("id"), kolom("pertanyaan")
    k_acuan, k_rujukan = kolom("jawaban acuan"), kolom("rujukan")
    if k_tanya is None:
        raise ValueError("Kolom 'Pertanyaan' tidak ditemukan di tab B_Pertanyaan.")

    def ambil(r, k):
        return "" if k is None or k >= len(r) or r[k] is None else str(r[k]).strip()

    data = []
    for nomor, r in enumerate(baris[1:], 2):
        if ambil(r, k_tanya):
            data.append({"id": ambil(r, k_id) or f"baris {nomor}", "pertanyaan": ambil(r, k_tanya),
                         "acuan": ambil(r, k_acuan), "rujukan": ambil(r, k_rujukan)})
    return data


NAMA_KONFIGURASI = {"A": "A - Gemini tanpa RAG", "B": "B - Gemini + RAG",
                    "C": "C - Gemini + RAG + Tool Calling + Eligibility Checker"}


def _tulis_hasil_uji(path: Path, baris: list[dict], konfigurasi: str, info_indeks: dict | None,
                     dataset: Path) -> None:
    pakai_rag = konfigurasi != "A"
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    huruf = "Arial"
    kepala_isi = PatternFill("solid", fgColor="1F4E78")
    isian = PatternFill("solid", fgColor="FFF2CC")
    garis = Side(style="thin", color="BFBFBF")
    tepi = Border(left=garis, right=garis, top=garis, bottom=garis)
    bungkus = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    ws = wb.active
    ws.title = "Hasil"
    kolom = [("ID", 7), ("Pertanyaan", 38), ("Jawaban Sistem", 70), ("Sumber Diambil", 45),
             ("Skor Tertinggi", 10), ("Jawaban Acuan", 45), ("Rujukan Acuan", 22),
             ("Retrieval Tepat?", 14), ("Jawaban Benar?", 14), ("Catatan Penilai", 30), ("Durasi (detik)", 10)]
    if konfigurasi == "C":
        kolom.append(("Alat Dipanggil", 45))
    for j, (nama, lebar) in enumerate(kolom, 1):
        sel = ws.cell(row=1, column=j, value=nama)
        sel.font = Font(name=huruf, bold=True, color="FFFFFF", size=10)
        sel.fill, sel.border = kepala_isi, tepi
        sel.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[sel.column_letter].width = lebar
    for i, b in enumerate(baris, 2):
        nilai = [b["id"], b["pertanyaan"], b["jawaban"], b["sumber_teks"], b["skor"], b["acuan"],
                 b["rujukan"], None if pakai_rag else "n/a", None, None, b["durasi"]]
        if konfigurasi == "C":
            nilai.append(b.get("alat_teks", "-"))
        for j, v in enumerate(nilai, 1):
            sel = ws.cell(row=i, column=j, value=v)
            sel.font, sel.border, sel.alignment = Font(name=huruf, size=10), tepi, bungkus
        ws.cell(row=i, column=5).number_format = "0.000"
        for j in ((8, 9, 10) if pakai_rag else (9, 10)):
            ws.cell(row=i, column=j).fill = isian
    akhir = max(2, len(baris) + 1)
    dv1 = DataValidation(type="list", formula1='"Ya,Sebagian,Tidak"', allow_blank=True)
    dv2 = DataValidation(type="list", formula1='"Benar,Sebagian,Salah"', allow_blank=True)
    if pakai_rag:
        ws.add_data_validation(dv1)
        dv1.add(f"H2:H{akhir}")
    ws.add_data_validation(dv2)
    dv2.add(f"I2:I{akhir}")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(kolom)).column_letter}{akhir}"

    wi = wb.create_sheet("Info")
    info = [
        ("Konfigurasi", NAMA_KONFIGURASI[konfigurasi]),
        ("Model LLM", CFG.model_llm),
        ("Thinking level", CFG.thinking_level or "(bawaan model)"),
        ("Model embedding", CFG.model_embedding if pakai_rag else "-"),
        ("Dimensi embedding", CFG.embed_dim if pakai_rag else "-"),
        ("Top-k", CFG.top_k if pakai_rag else "-"),
        ("Ukuran chunk / overlap", f"{CFG.chunk_size} / {CFG.chunk_overlap}" if pakai_rag else "-"),
        ("Jumlah chunk di indeks", (info_indeks or {}).get("jumlah_chunk", "-")),
        ("Indeks dibuat", (info_indeks or {}).get("dibuat", "-")),
        ("Dataset", str(dataset)),
        ("Jumlah pertanyaan dijalankan", len(baris)),
        ("Waktu uji", datetime.now().isoformat(timespec="seconds")),
        ("Petunjuk penilaian", "Isi kolom kuning: Retrieval Tepat? (Ya/Sebagian/Tidak), "
                               "Jawaban Benar? (Benar/Sebagian/Salah), dan catatan."),
    ]
    for i, (k, v) in enumerate(info, 1):
        wi.cell(row=i, column=1, value=k).font = Font(name=huruf, bold=True, size=10)
        sel = wi.cell(row=i, column=2, value=v)
        sel.font, sel.alignment = Font(name=huruf, size=10), Alignment(wrap_text=True, vertical="top")
    wi.column_dimensions["A"].width = 30
    wi.column_dimensions["B"].width = 80
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def ringkas_alat(daftar: list[dict]) -> str:
    if not daftar:
        return "(tidak ada)"
    return "\n".join(f"{a['alat']}({json.dumps(a['argumen'], ensure_ascii=False)})" for a in daftar)


def mode_uji(dataset: Path, konfigurasi: str, top_k: int | None, batas: int | None,
             jeda: float, sertakan_dicabut: bool | None) -> int:
    pakai_rag = konfigurasi != "A"
    if not dataset.exists():
        print(f"File dataset tidak ditemukan: {dataset}")
        return 1
    try:
        data = _baca_pertanyaan(dataset)
    except ValueError as e:
        print(e)
        return 1
    if batas:
        data = data[:batas]
    if not data:
        print("Tidak ada pertanyaan di tab B_Pertanyaan.")
        return 1

    indeks = None
    if pakai_rag:
        from indeks_vektor import IndeksVektor
        indeks = IndeksVektor()
    print(f"Mode uji konfigurasi {NAMA_KONFIGURASI[konfigurasi]}: {len(data)} pertanyaan, jeda {jeda:g} detik.")

    baris = []
    for n, d in enumerate(data, 1):
        print(f"[{n}/{len(data)}] {d['id']}: {d['pertanyaan'][:70]}")
        try:
            if konfigurasi == "C":
                from agent import Agen
                hasil = Agen(indeks, top_k=top_k).tanya(d["pertanyaan"])  # percakapan baru per pertanyaan
            else:
                hasil = jawab(d["pertanyaan"], pakai_rag, top_k, indeks, sertakan_dicabut)
        except llm.GeminiError as e:
            print(f"\nBerhenti karena kesalahan API:\n{e}\nHasil yang sudah didapat tetap disimpan.")
            break
        sumber_teks = "\n".join(_baris_sumber(i, s, hasil["dirujuk"]) for i, s in enumerate(hasil["sumber"], 1))
        baris.append({**d, "jawaban": hasil["jawaban"], "sumber_teks": sumber_teks or "-",
                      "skor": hasil["sumber"][0]["skor"] if hasil["sumber"] else None,
                      "durasi": hasil["durasi"], "alat_teks": ringkas_alat(hasil.get("alat", []))})
        _catat_log(d["pertanyaan"], hasil, pakai_rag, konfigurasi)
        if n < len(data) and jeda > 0:
            time.sleep(jeda)

    if not baris:
        return 1
    label = {"A": "A_tanpaRAG", "B": "B_RAG", "C": "C_agen"}[konfigurasi]
    keluaran = HASIL_DIR / f"uji_{label}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    _tulis_hasil_uji(keluaran, baris, konfigurasi, indeks.info if indeks else None, dataset)
    try:
        tampil = keluaran.relative_to(ROOT)
    except ValueError:
        tampil = keluaran
    print(f"\nSelesai: {len(baris)} jawaban disimpan di {tampil}")
    print("Buka file itu dan isi kolom penilaian (berwarna kuning).")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Chatbot konsultasi JAD berbasis RAG (Gemini).")
    parser.add_argument("--tanya", metavar="TEKS", help="ajukan satu pertanyaan lalu selesai")
    parser.add_argument("--uji", nargs="?", const=str(DATASET_DEFAULT), metavar="FILE_XLSX",
                        help="jalankan semua pertanyaan di tab B_Pertanyaan (bawaan: data/dataset.xlsx)")
    parser.add_argument("--tanpa-rag", action="store_true", help="Konfigurasi A: Gemini tanpa RAG (pembanding)")
    parser.add_argument("--agent", action="store_true",
                        help="mode uji untuk Konfigurasi C (agen dengan tool calling)")
    parser.add_argument("--top-k", type=int, help=f"jumlah chunk yang diambil (bawaan {CFG.top_k})")
    parser.add_argument("--batas", type=int, help="mode uji: hanya N pertanyaan pertama")
    parser.add_argument("--jeda", type=float, default=CFG.jeda_uji,
                        help=f"mode uji: jeda antar-pertanyaan dalam detik (bawaan {CFG.jeda_uji:g})")
    parser.add_argument("--sertakan-dicabut", action="store_true", default=None,
                        help="ikutkan dokumen berstatus 'dicabut' dalam pencarian")
    args = parser.parse_args(argv)
    pakai_rag = not args.tanpa_rag

    try:
        if args.uji:
            konfigurasi = "A" if args.tanpa_rag else ("C" if args.agent else "B")
            return mode_uji(Path(args.uji), konfigurasi, args.top_k, args.batas, args.jeda, args.sertakan_dicabut)
        if args.agent:
            print("Untuk tanya jawab dengan agen, jalankan: python src/agent.py")
            return 1
        if args.tanya:
            hasil = jawab(args.tanya, pakai_rag, args.top_k, sertakan_dicabut=args.sertakan_dicabut)
            cetak_hasil(hasil)
            _catat_log(args.tanya, hasil, pakai_rag)
            return 0
        return mode_interaktif(pakai_rag, args.top_k, args.sertakan_dicabut)
    except (FileNotFoundError, RuntimeError) as e:
        print(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
