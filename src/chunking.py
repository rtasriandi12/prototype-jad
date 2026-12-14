"""Membaca dokumen di data/processed (*.md) dan memecahnya menjadi chunk.

Strategi: chunking berbasis struktur dokumen regulasi.
1. Teks dibagi per bagian (BAB, Bagian, Paragraf, Pasal, atau judul berhuruf kapital/Markdown).
2. Setiap bagian dipecah lagi bila lebih panjang dari CHUNK_SIZE, tanpa memotong tabel
   di tengah baris (baris kepala tabel diulang di setiap potongan).
3. Setiap chunk menyimpan judul dokumen, jalur bagian, dan nomor halaman untuk rujukan.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

RE_HALAMAN = re.compile(r"^<!--\s*halaman:\s*(\d+)\s*-->$", re.I)
RE_KOMENTAR = re.compile(r"^<!--.*-->$")
RE_JUDUL_MD = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
RE_BAB = re.compile(r"^BAB\s+[IVXLC]+\b")
RE_BAGIAN = re.compile(r"^Bagian\s+Ke[a-z]+\b")
RE_PARAGRAF = re.compile(r"^Paragraf\s+\d+\b")
RE_PASAL = re.compile(r"^Pasal\s+\d+[A-Z]?$")
RE_TANPA_JUDUL = re.compile(r"^(BAB\s+[IVXLC]+|Bagian\s+Ke[a-z]+|Paragraf\s+\d+)$")
RE_ROMAWI = re.compile(r"^[IVXLC]{2,}\.\s+\S")   # II. KETENTUAN ...
RE_HURUF = re.compile(r"^[A-Z]\.\s+\S")           # A. PERSYARATAN ...
RE_ANGKA = re.compile(r"^\d{1,2}\.\s+\S")         # 1. KETENTUAN ...
RE_AWAL_DAFTAR = re.compile(r"^(\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|\([a-z0-9]{1,4}\)|[-•▪●◦‣*])\s+")
RE_PEMISAH_TABEL = re.compile(r"^\|\s*:?-{3,}")
RE_KALIMAT = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z0-9(\"'])")


@dataclass
class Paragraf:
    teks: str
    halaman: int | None
    tabel: bool


@dataclass
class Dokumen:
    meta: dict
    isi: str
    path: Path

    @property
    def id(self) -> str:
        return self.meta.get("id") or self.path.stem

    @property
    def judul(self) -> str:
        return self.meta.get("judul") or self.path.stem


@dataclass
class Chunk:
    id: str
    doc_id: str
    judul: str
    jenis: str
    status: str
    sumber: str
    bagian: str
    halaman: str
    teks: str

    def judul_lengkap(self) -> str:
        """Judul dokumen + jalur bagian; dipakai sebagai 'title' saat embedding."""
        return f"{self.judul} — {self.bagian}" if self.bagian else self.judul

    def ke_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- membaca berkas

def baca_front_matter(teks: str) -> tuple[dict, str]:
    """Memisahkan blok metadata '---' di awal file dari isi dokumen."""
    if not teks.lstrip("﻿").startswith("---"):
        return {}, teks
    baris = teks.lstrip("﻿").splitlines()
    meta: dict = {}
    for i in range(1, len(baris)):
        s = baris[i].strip()
        if s == "---":
            return meta, "\n".join(baris[i + 1:])
        if not s or s.startswith("#") or ":" not in s:
            continue
        kunci, nilai = s.split(":", 1)
        meta[kunci.strip().lower()] = nilai.strip()
    return {}, teks  # tidak ada penutup '---'


def muat_dokumen(folder: Path) -> list[Dokumen]:
    dokumen = []
    for path in sorted(folder.glob("*.md")):
        if path.name.startswith("_"):
            continue  # file berawalan _ diabaikan (misalnya catatan pribadi)
        meta, isi = baca_front_matter(path.read_text(encoding="utf-8-sig", errors="replace"))
        dokumen.append(Dokumen(meta, isi, path))
    return dokumen


def periksa_metadata(dok: Dokumen) -> list[str]:
    masalah = []
    if not dok.meta.get("id"):
        masalah.append(f"{dok.path.name}: 'id' kosong (sementara memakai nama file)")
    if "(isi" in dok.meta.get("judul", "") or not dok.meta.get("judul"):
        masalah.append(f"{dok.path.name}: 'judul' belum diisi")
    if "(isi" in dok.meta.get("jenis", "") or not dok.meta.get("jenis"):
        masalah.append(f"{dok.path.name}: 'jenis' belum diisi")
    if dok.meta.get("status", "berlaku").lower() not in ("berlaku", "dicabut"):
        masalah.append(f"{dok.path.name}: 'status' sebaiknya 'berlaku' atau 'dicabut'")
    return masalah


# ---------------------------------------------------------------- paragraf & judul

def _paragraf_dari_isi(isi: str) -> list[Paragraf]:
    hasil: list[Paragraf] = []
    halaman: int | None = None
    buffer: list[str] = []
    buffer_halaman: int | None = None
    buffer_tabel = False

    def tutup():
        nonlocal buffer, buffer_halaman, buffer_tabel
        if buffer:
            teks = "\n".join(buffer).strip()
            if teks:
                hasil.append(Paragraf(teks, buffer_halaman, buffer_tabel))
        buffer, buffer_halaman, buffer_tabel = [], None, False

    for baris in isi.splitlines():
        s = baris.strip()
        cocok = RE_HALAMAN.match(s)
        if cocok:
            tutup()
            halaman = int(cocok.group(1))
            continue
        if RE_KOMENTAR.match(s):
            continue
        if not s:
            tutup()
            continue
        adalah_tabel = s.startswith("|")
        if buffer and adalah_tabel != buffer_tabel:
            tutup()
        if not buffer:
            buffer_halaman, buffer_tabel = halaman, adalah_tabel
        buffer.append(s if adalah_tabel else baris.rstrip())
    tutup()
    return hasil


def _kapital(teks: str) -> bool:
    huruf = [c for c in teks if c.isalpha()]
    return len(huruf) >= 3 and all(c.isupper() for c in huruf)


def gaya_judul(teks: str) -> bool:
    """Judul bernomor bergaya 'A. Latar Belakang' / '1. Ruang Lingkup' (bukan kalimat biasa)."""
    s = teks.strip()
    if len(s) > 90 or s.endswith((".", ",", ";", ":")):
        return False
    cocok = re.match(r"^([IVXLC]{1,6}|[A-Z]|\d{1,2})\.\s+(.+)$", s)
    if not cocok:
        return False
    sisa = cocok.group(2)
    if _kapital(sisa):
        return True
    kata = [k for k in re.findall(r"[A-Za-z]+", sisa) if len(k) > 3]
    return bool(kata) and sum(k[0].isupper() for k in kata) / len(kata) >= 0.6 and sisa[0].isupper()


def deteksi_judul(teks: str):
    """Mengembalikan (tingkat, judul, perlu_judul_lanjutan) bila teks adalah judul bagian."""
    s = teks.strip()
    if "\n" in s or len(s) > 150:
        return None
    cocok = RE_JUDUL_MD.match(s)
    if cocok:
        return len(cocok.group(1)), cocok.group(2).strip(), False
    if RE_BAB.match(s):
        return 1, s, bool(RE_TANPA_JUDUL.match(s))
    if RE_BAGIAN.match(s):
        return 2, s, bool(RE_TANPA_JUDUL.match(s))
    if RE_PARAGRAF.match(s):
        return 3, s, bool(RE_TANPA_JUDUL.match(s))
    if RE_PASAL.match(s):
        return 4, s, False
    if (len(s) <= 120 and _kapital(s) and not s.endswith(".")) or gaya_judul(s):
        if RE_ROMAWI.match(s):
            return 1, s, False
        if RE_HURUF.match(s):
            return 2, s, False
        if RE_ANGKA.match(s):
            return 3, s, False
    return None


def _bisa_jadi_judul_lanjutan(p: Paragraf) -> bool:
    s = p.teks.strip()
    return (not p.tabel and "\n" not in s and len(s) <= 120 and not s.endswith(".")
            and deteksi_judul(s) is None and not RE_AWAL_DAFTAR.match(s))


def _jenis_nomor_lemah(teks: str) -> str | None:
    """'huruf'/'angka'/'romawi' untuk judul bernomor bergaya Title Case (bukan huruf kapital semua)."""
    s = teks.strip()
    if not gaya_judul(s) or _kapital(s):
        return None
    awal = s.split(".", 1)[0]
    if awal.isdigit():
        return "angka"
    return "huruf" if len(awal) == 1 else "romawi"


def _bagi_per_bagian(paragraf: list[Paragraf]) -> list[tuple[str, list[Paragraf]]]:
    baris_pertama = [p.teks.partition("\n")[0] for p in paragraf]
    judul = [None if p.tabel else deteksi_judul(b) for p, b in zip(paragraf, baris_pertama)]
    # Judul bernomor yang berurutan tanpa isi di antaranya (mis. "1. Surat Pengantar",
    # "2. Daftar Riwayat Hidup") lebih mungkin daftar biasa daripada judul bagian.
    lemah = [_jenis_nomor_lemah(b) if j else None for j, b in zip(judul, baris_pertama)]
    for i, jenis in enumerate(lemah):
        if jenis and ((i > 0 and lemah[i - 1] == jenis) or (i + 1 < len(lemah) and lemah[i + 1] == jenis)):
            judul[i] = None

    bagian: list[tuple[str, list[Paragraf]]] = []
    tumpukan: list[tuple[int, str]] = []
    isi_bagian: list[Paragraf] = []
    judul_tanpa_isi: Paragraf | None = None  # judul terakhir yang belum diikuti isi
    menunggu_judul = False

    def jalur() -> str:
        return " > ".join(j for _, j in tumpukan)

    def simpan():
        if isi_bagian:
            bagian.append((jalur(), list(isi_bagian)))
            isi_bagian.clear()

    for p, b, jd in zip(paragraf, baris_pertama, judul):
        if menunggu_judul and _bisa_jadi_judul_lanjutan(p):
            tingkat, teks_judul = tumpukan[-1]
            tumpukan[-1] = (tingkat, f"{teks_judul} {p.teks.strip()}")
            if judul_tanpa_isi is not None:
                judul_tanpa_isi = Paragraf(f"{judul_tanpa_isi.teks} {p.teks.strip()}", judul_tanpa_isi.halaman, False)
            menunggu_judul = False
            continue
        menunggu_judul = False

        if jd is None:
            isi_bagian.append(p)
            judul_tanpa_isi = None
            continue

        tingkat, teks_judul, menunggu_judul = jd
        simpan()
        if judul_tanpa_isi is not None and tumpukan and tumpukan[-1][0] >= tingkat:
            # Judul sebelumnya tidak punya isi maupun subbagian: simpan teksnya agar tidak hilang.
            bagian.append((jalur(), [judul_tanpa_isi]))
        while tumpukan and tumpukan[-1][0] >= tingkat:
            tumpukan.pop()
        tumpukan.append((tingkat, teks_judul))
        judul_tanpa_isi = Paragraf(b.strip(), p.halaman, False)
        sisa = p.teks.partition("\n")[2]
        if sisa.strip():
            isi_bagian.append(Paragraf(sisa.strip(), p.halaman, False))
            judul_tanpa_isi = None
            menunggu_judul = False
    simpan()
    if judul_tanpa_isi is not None and tumpukan:
        bagian.append((jalur(), [judul_tanpa_isi]))
    return bagian


# ---------------------------------------------------------------- pemecahan

def _pecah_tabel(p: Paragraf, ukuran: int) -> list[Paragraf]:
    baris = p.teks.split("\n")
    kepala = baris[:2] if len(baris) >= 2 and RE_PEMISAH_TABEL.match(baris[1]) else []
    isi = baris[len(kepala):]
    potongan, sekarang = [], []
    panjang_kepala = sum(len(b) + 1 for b in kepala)
    panjang = panjang_kepala
    for b in isi:
        if sekarang and panjang + len(b) + 1 > ukuran:
            potongan.append(Paragraf("\n".join(kepala + sekarang), p.halaman, True))
            sekarang, panjang = [], panjang_kepala
        sekarang.append(b)
        panjang += len(b) + 1
    if sekarang:
        potongan.append(Paragraf("\n".join(kepala + sekarang), p.halaman, True))
    return potongan


def _pecah_kalimat(p: Paragraf, ukuran: int) -> list[Paragraf]:
    potongan, sekarang = [], ""
    for kalimat in RE_KALIMAT.split(p.teks):
        while len(kalimat) > ukuran:  # kalimat sangat panjang: potong di batas kata
            batas = kalimat.rfind(" ", 0, ukuran)
            batas = batas if batas > 0 else ukuran
            if sekarang:
                potongan.append(sekarang)
                sekarang = ""
            potongan.append(kalimat[:batas].strip())
            kalimat = kalimat[batas:].strip()
        if sekarang and len(sekarang) + 1 + len(kalimat) > ukuran:
            potongan.append(sekarang)
            sekarang = kalimat
        else:
            sekarang = f"{sekarang} {kalimat}".strip()
    if sekarang:
        potongan.append(sekarang)
    return [Paragraf(t, p.halaman, False) for t in potongan if t]


def _ekor_overlap(isi: list[Paragraf], overlap: int) -> list[Paragraf]:
    """Kalimat terakhir dari chunk sebelumnya, diulang di awal chunk berikutnya."""
    if overlap <= 0:
        return []
    for p in reversed(isi):
        if p.tabel:
            return []
        ekor: list[str] = []
        for kalimat in reversed(RE_KALIMAT.split(p.teks)):
            if sum(len(k) + 1 for k in ekor) + len(kalimat) > overlap:
                break
            ekor.insert(0, kalimat)
        if ekor:
            return [Paragraf(" ".join(ekor), p.halaman, False)]
        # Kalimat terakhir lebih panjang dari overlap: ambil potongan akhirnya di batas kata.
        potongan = p.teks[-overlap:]
        spasi = potongan.find(" ")
        potongan = potongan[spasi + 1:] if 0 <= spasi < len(potongan) - 1 else potongan
        return [Paragraf("… " + potongan.strip(), p.halaman, False)] if potongan.strip() else []
    return []


def _kemas(paragraf: list[Paragraf], ukuran: int, overlap: int) -> list[list[Paragraf]]:
    unit: list[Paragraf] = []
    for p in paragraf:
        if len(p.teks) <= ukuran:
            unit.append(p)
        elif p.tabel:
            unit.extend(_pecah_tabel(p, ukuran))
        else:
            unit.extend(_pecah_kalimat(p, ukuran))

    kelompok: list[list[Paragraf]] = []
    sekarang: list[Paragraf] = []
    panjang = 0
    for u in unit:
        tambahan = len(u.teks) + (2 if sekarang else 0)
        if sekarang and panjang + tambahan > ukuran:
            kelompok.append(sekarang)
            sekarang = _ekor_overlap(sekarang, overlap)
            panjang = sum(len(x.teks) for x in sekarang)
            tambahan = len(u.teks) + (2 if sekarang else 0)
        sekarang.append(u)
        panjang += tambahan
    if sekarang:
        kelompok.append(sekarang)
    return kelompok


def _rentang_halaman(isi: list[Paragraf]) -> str:
    nomor = sorted({p.halaman for p in isi if p.halaman is not None})
    if not nomor:
        return ""
    return str(nomor[0]) if nomor[0] == nomor[-1] else f"{nomor[0]}-{nomor[-1]}"


def pecah_dokumen(dok: Dokumen, ukuran: int, overlap: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    for jalur, isi in _bagi_per_bagian(_paragraf_dari_isi(dok.isi)):
        for kelompok in _kemas(isi, ukuran, overlap):
            teks = "\n\n".join(p.teks for p in kelompok).strip()
            if not teks:
                continue
            chunks.append(Chunk(
                id=f"{dok.id}-{len(chunks) + 1:04d}",
                doc_id=dok.id,
                judul=dok.judul,
                jenis=dok.meta.get("jenis", ""),
                status=(dok.meta.get("status") or "berlaku").lower(),
                sumber=dok.meta.get("sumber", dok.path.name),
                bagian=jalur,
                halaman=_rentang_halaman(kelompok),
                teks=teks,
            ))
    return chunks
