"""Ekstraksi teks dari PDF, DOCX, dan TXT/MD menjadi Markdown sederhana.

Hasil ekstraksi otomatis SELALU perlu diperiksa manusia, terutama tabel,
sebelum dipakai sebagai basis pengetahuan.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from pathlib import Path

from chunking import gaya_judul

FORMAT_DIDUKUNG = (".pdf", ".docx", ".txt", ".md")

RE_NOMOR_HALAMAN = re.compile(
    r"^[\s\-–—]*(hal(aman)?\.?\s*)?\d{1,4}(\s*(dari|/)\s*\d{1,4})?[\s\-–—]*$", re.I
)
RE_AWAL_DAFTAR = re.compile(r"^(\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|\([a-z0-9]{1,4}\)|[-•▪●◦‣])\s+")
RE_JUDUL_STRUKTUR = re.compile(
    r"^(BAB\s+[IVXLC]+\b|Bagian\s+Ke[a-z]+\b|Paragraf\s+\d+\b|Pasal\s+\d+[A-Z]?$|LAMPIRAN\b)"
)
AKHIR_KALIMAT = (".", ":", ";", "!", "?")
ZONA_TEPI = 0.08  # 8% bagian atas/bawah halaman dianggap area header/footer


# ---------------------------------------------------------------- tabel

def _bersihkan_sel(sel) -> str:
    if sel is None:
        return ""
    return re.sub(r"\s+", " ", str(sel)).replace("|", "/").strip()


def bersihkan_tabel(baris_tabel) -> list[list[str]]:
    """Merapikan sel tabel; baris kosong dan kolom yang seluruhnya kosong dibuang."""
    baris = [[_bersihkan_sel(c) for c in r] for r in baris_tabel if r is not None]
    baris = [r for r in baris if any(r)]
    if not baris:
        return []
    lebar = max(len(r) for r in baris)
    baris = [r + [""] * (lebar - len(r)) for r in baris]
    kolom_terisi = [j for j in range(lebar) if any(r[j] for r in baris)]
    if len(kolom_terisi) < 2:
        return []
    return [[r[j] for j in kolom_terisi] for r in baris]


def tabel_ke_markdown(baris_tabel) -> str:
    """Mengubah tabel (daftar baris berisi sel) menjadi tabel Markdown."""
    baris = bersihkan_tabel(baris_tabel)
    if len(baris) < 2:
        return ""
    kepala = [h if h else f"Kolom {i + 1}" for i, h in enumerate(baris[0])]
    keluaran = ["| " + " | ".join(kepala) + " |", "|" + "|".join(["---"] * len(kepala)) + "|"]
    keluaran += ["| " + " | ".join(r) + " |" for r in baris[1:]]
    return "\n".join(keluaran)


# ---------------------------------------------------------------- PDF

def _cari_tabel(halaman_pdf):
    """Mengembalikan daftar (kotak, baris_tabel) untuk setiap tabel yang terdeteksi."""
    hasil = []
    try:
        daftar = halaman_pdf.find_tables()
    except Exception:
        return hasil
    for t in daftar:
        try:
            baris = bersihkan_tabel(t.extract())
        except Exception:
            continue
        if baris:
            hasil.append((tuple(t.bbox), baris))
    return hasil


def _di_luar_tabel(obj, kotak_tabel) -> bool:
    if obj.get("object_type") != "char":
        return True
    xm = (obj["x0"] + obj["x1"]) / 2
    ym = (obj["top"] + obj["bottom"]) / 2
    for x0, atas, x1, bawah in kotak_tabel:
        if x0 <= xm <= x1 and atas <= ym <= bawah:
            return False
    return True


def _normal(teks: str) -> str:
    return re.sub(r"\d+", "#", teks.lower()).strip()


def _di_tepi(item, tinggi: float) -> bool:
    return item["top"] < ZONA_TEPI * tinggi or item["bottom"] > (1 - ZONA_TEPI) * tinggi


def _buang_header_footer(halaman: list[dict]) -> int:
    """Membuang nomor halaman dan baris yang berulang di tepi atas/bawah banyak halaman."""
    jumlah = len(halaman)
    hitung = Counter()
    for h in halaman:
        hitung.update({_normal(it["teks"]) for it in h["items"]
                       if it["jenis"] == "baris" and _di_tepi(it, h["tinggi"])})
    batas = max(2, round(0.4 * jumlah)) if jumlah >= 3 else None
    dibuang = 0
    for h in halaman:
        tersisa = []
        for it in h["items"]:
            if it["jenis"] == "baris" and _di_tepi(it, h["tinggi"]):
                if RE_NOMOR_HALAMAN.match(it["teks"]) or (batas and hitung[_normal(it["teks"])] >= batas):
                    dibuang += 1
                    continue
            tersisa.append(it)
        h["items"] = tersisa
    return dibuang


def _kapital(teks: str) -> bool:
    huruf = [c for c in teks if c.isalpha()]
    return len(huruf) >= 3 and all(c.isupper() for c in huruf) and len(teks) <= 120


def _awal_blok_baru(teks: str) -> bool:
    return bool(RE_AWAL_DAFTAR.match(teks) or RE_JUDUL_STRUKTUR.match(teks) or _kapital(teks))


def _paragraf_judul(paragraf: list[str]) -> bool:
    if len(paragraf) != 1:
        return False
    s = paragraf[0]
    return bool(RE_JUDUL_STRUKTUR.match(s) and len(s) <= 120) or _kapital(s) or gaya_judul(s)


def _boleh_sambung(baris_akhir: str, baris_baru: str) -> bool:
    """Apakah baris pertama halaman baru melanjutkan paragraf dari halaman sebelumnya."""
    if baris_akhir.endswith(AKHIR_KALIMAT) or _awal_blok_baru(baris_baru):
        return False
    return baris_baru[:1].islower()


def _gabung_baris(baris: list[str]) -> str:
    teks = baris[0]
    for b in baris[1:]:
        if teks.endswith("-") and not teks.endswith(" -"):
            teks += b  # kata yang terpotong di akhir baris
        else:
            teks += " " + b
    return re.sub(r"[ \t]+", " ", teks).strip()


def _persentil(nilai: list[float], p: float) -> float:
    urut = sorted(nilai)
    return urut[min(len(urut) - 1, max(0, int(round(p * (len(urut) - 1)))))]


def _susun_paragraf(halaman: list[dict]) -> str:
    blok: list[str] = []
    paragraf: list[str] = []
    tabel_aktif: dict | None = None  # tabel terakhir, bisa berlanjut di halaman berikutnya

    def tutup():
        nonlocal tabel_aktif
        if paragraf:
            blok.append(_gabung_baris(paragraf))
            paragraf.clear()
            tabel_aktif = None

    for h in halaman:
        items = h["items"]
        baris_saja = [it for it in items if it["jenis"] == "baris"]
        tinggi = [it["bottom"] - it["top"] for it in baris_saja]
        tinggi_baris = statistics.median(tinggi) if tinggi else 10.0
        celah = [b["top"] - a["bottom"] for a, b in zip(items, items[1:])
                 if a["jenis"] == b["jenis"] == "baris"
                 and -0.5 * tinggi_baris <= b["top"] - a["bottom"] < 3 * tinggi_baris]
        # Jarak antarbaris di dalam paragraf biasanya jarak yang paling kecil.
        celah_dasar = _persentil(celah, 0.2) if celah else 0.3 * tinggi_baris
        ambang = celah_dasar + 0.45 * tinggi_baris
        kanan = _persentil([it["x1"] for it in baris_saja], 0.9) if baris_saja else 0.0
        kiri = min((it["x0"] for it in baris_saja), default=0.0)
        batas_baris_pendek = kanan - 0.12 * max(1.0, kanan - kiri)

        penanda = f"<!-- halaman: {h['no']} -->"
        penanda_ditulis = False
        sebelumnya = None

        def tulis_penanda():
            nonlocal penanda_ditulis
            if not penanda_ditulis:
                blok.append(penanda)
                penanda_ditulis = True

        for it in items:
            if it["jenis"] == "tabel":
                baris_tabel = it["baris"]
                sambungan = (sebelumnya is None and not paragraf and tabel_aktif is not None
                             and len(baris_tabel[0]) == tabel_aktif["kolom"])
                if sambungan:
                    # Tabel yang terpotong pergantian halaman: gabungkan dengan tabel sebelumnya.
                    if baris_tabel[0] == tabel_aktif["baris"][0]:
                        baris_tabel = baris_tabel[1:]  # baris kepala yang diulang
                    tabel_aktif["baris"].extend(baris_tabel)
                    blok[tabel_aktif["indeks"]] = tabel_ke_markdown(tabel_aktif["baris"])
                else:
                    tutup()
                    tulis_penanda()
                    md = tabel_ke_markdown(baris_tabel)
                    if md:
                        blok.append(md)
                        tabel_aktif = {"indeks": len(blok) - 1, "baris": [list(r) for r in baris_tabel],
                                       "kolom": len(baris_tabel[0])}
                    else:  # tabel satu baris: tulis sebagai teks biasa
                        blok.append(" | ".join(baris_tabel[0]))
                        tabel_aktif = None
                sebelumnya = it
                continue

            teks = it["teks"]
            if sebelumnya is None:
                baru = not (paragraf and _boleh_sambung(paragraf[-1], teks))
            elif sebelumnya["jenis"] == "tabel":
                baru = True
            else:
                baru = (it["top"] - sebelumnya["bottom"] > ambang
                        or _awal_blok_baru(teks)
                        or _paragraf_judul(paragraf)
                        or (paragraf[-1].endswith(AKHIR_KALIMAT) and sebelumnya["x1"] < batas_baris_pendek))
            if baru:
                tutup()
                tulis_penanda()
            paragraf.append(teks)
            tabel_aktif = None
            sebelumnya = it
        if not penanda_ditulis:
            blok.append(penanda)
    tutup()
    return "\n\n".join(blok)


def ekstrak_pdf(path: Path, deteksi_tabel: bool = True):
    try:
        import pdfplumber
    except ImportError as e:
        raise RuntimeError("pdfplumber belum terpasang. Jalankan: pip install -r requirements.txt") from e

    halaman = []
    jumlah_tabel = 0
    with pdfplumber.open(str(path)) as pdf:
        for nomor, hal in enumerate(pdf.pages, 1):
            tabel = _cari_tabel(hal) if deteksi_tabel else []
            jumlah_tabel += len(tabel)
            sumber = hal
            if tabel:
                kotak = [k for k, _ in tabel]
                sumber = hal.filter(lambda obj, k=kotak: _di_luar_tabel(obj, k))
            items = []
            for b in sumber.extract_text_lines(strip=True, return_chars=False):
                teks = b["text"].strip()
                if teks:
                    items.append({"jenis": "baris", "top": b["top"], "bottom": b["bottom"],
                                  "x0": b["x0"], "x1": b["x1"], "teks": teks})
            for (x0, atas, x1, bawah), baris_tabel in tabel:
                items.append({"jenis": "tabel", "top": atas, "bottom": bawah, "x0": x0, "x1": x1,
                              "baris": baris_tabel, "teks": ""})
            items.sort(key=lambda it: (it["top"], it["x0"]))
            halaman.append({"no": nomor, "tinggi": float(hal.height), "items": items})

    karakter = sum(len(it["teks"]) + sum(len(c) for r in it.get("baris", []) for c in r)
                   for h in halaman for it in h["items"])
    dibuang = _buang_header_footer(halaman)
    teks = _susun_paragraf(halaman)
    info = {
        "halaman": len(halaman),
        "tabel": jumlah_tabel,
        "karakter": karakter,
        "baris_tepi_dibuang": dibuang,
        "kemungkinan_scan": karakter < 100 * max(1, len(halaman)),
    }
    return teks, info


# ---------------------------------------------------------------- DOCX

def ekstrak_docx(path: Path):
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as e:
        raise RuntimeError("python-docx belum terpasang. Jalankan: pip install -r requirements.txt") from e

    dokumen = Document(str(path))
    blok: list[str] = []
    jumlah_tabel = 0
    for elemen in dokumen.element.body.iterchildren():
        tag = elemen.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(elemen, dokumen)
            teks = p.text.strip()
            if not teks:
                continue
            gaya = (p.style.name if p.style is not None else "") or ""
            cocok = re.match(r"(heading|judul)\s*(\d)", gaya, re.I)
            if cocok:
                blok.append("#" * min(int(cocok.group(2)), 6) + " " + teks)
            elif gaya.lower().startswith("title"):
                blok.append("# " + teks)
            elif "list" in gaya.lower() and not RE_AWAL_DAFTAR.match(teks):
                blok.append("- " + teks)
            else:
                blok.append(teks)
        elif tag == "tbl":
            tabel = Table(elemen, dokumen)
            md = tabel_ke_markdown([[sel.text for sel in baris.cells] for baris in tabel.rows])
            if md:
                blok.append(md)
                jumlah_tabel += 1
    teks = "\n\n".join(blok)
    return teks, {"halaman": None, "tabel": jumlah_tabel, "karakter": len(teks),
                  "baris_tepi_dibuang": 0, "kemungkinan_scan": False}


# ---------------------------------------------------------------- umum

def ekstrak(path: Path, deteksi_tabel: bool = True):
    """Mengembalikan (teks_markdown, info)."""
    akhiran = path.suffix.lower()
    if akhiran == ".pdf":
        return ekstrak_pdf(path, deteksi_tabel)
    if akhiran == ".docx":
        return ekstrak_docx(path)
    if akhiran in (".txt", ".md"):
        teks = path.read_text(encoding="utf-8-sig", errors="replace")
        return teks, {"halaman": None, "tabel": teks.count("\n|---"), "karakter": len(teks),
                      "baris_tepi_dibuang": 0, "kemungkinan_scan": False}
    raise ValueError(f"Format {akhiran} belum didukung (didukung: {', '.join(FORMAT_DIDUKUNG)})")
