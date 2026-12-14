"""Tahap 6: Agen konsultasi JAD dengan tool calling (Konfigurasi C).

Agen (Gemini) memutuskan sendiri kapan memakai dua alat:
  - cari_regulasi      : mencari potongan regulasi di indeks RAG
  - periksa_kelayakan  : Eligibility Checker berbasis aturan (src/checker.py)

Pemakaian:
  python src/agent.py                              tanya jawab interaktif (bisa bertanya balik)
  python src/agent.py --tanya "Saya Lektor, ..."   satu pesan
  python src/agent.py --uji-profil                 uji skenario tab C_Profil (Konfigurasi C)
  python src/agent.py --uji-profil --konfigurasi B pembanding: Gemini + RAG tanpa alat
  python src/agent.py --uji-profil --konfigurasi A pembanding: Gemini saja
Pertanyaan konsultasi (tab B_Pertanyaan) untuk Konfigurasi C: python src/rag.py --uji --agent
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import checker
import llm
from config import CFG, DATASET_DEFAULT, HASIL_DIR, ROOT

PILIHAN_JABATAN = ["Asisten Ahli", "Lektor", "Lektor Kepala", "Profesor"]
PILIHAN_PUTUSAN = ["Memenuhi", "Belum memenuhi", "Perlu verifikasi", "Data belum lengkap"]
RE_PUTUSAN = re.compile(r"PUTUSAN\s*\**\s*:\s*\**\s*(memenuhi|belum memenuhi|perlu verifikasi|data belum lengkap)",
                        re.I)
RE_RUJUKAN = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
         "September", "Oktober", "November", "Desember"]

DEKLARASI_ALAT = [
    {
        "name": "cari_regulasi",
        "description": ("Mencari potongan dokumen regulasi kenaikan jabatan akademik dosen (juknis, peraturan, "
                        "SOP). Gunakan untuk setiap pertanyaan tentang aturan, syarat, prosedur, atau dokumen."),
        "parameters": {
            "type": "object",
            "properties": {
                "pertanyaan": {"type": "string", "description": "Kalimat pencarian dalam bahasa Indonesia."},
            },
            "required": ["pertanyaan"],
        },
    },
    {
        "name": "periksa_kelayakan",
        "description": ("Eligibility Checker: memeriksa apakah dosen memenuhi syarat kenaikan SATU jenjang jabatan "
                        "akademik menurut Kepmendiktisaintek 39/M/KEP/2026. Isi hanya data yang disebutkan pengguna; "
                        "data yang tidak disebutkan biarkan kosong. Hasilnya berisi status tiap syarat, data yang "
                        "masih kurang, rujukan juknis, dan putusan."),
        "parameters": {
            "type": "object",
            "properties": {
                "jabatan_saat_ini": {"type": "string", "enum": PILIHAN_JABATAN},
                "jabatan_tujuan": {"type": "string", "enum": PILIHAN_JABATAN[1:]},
                "status_kepegawaian": {"type": "string", "enum": ["PNS", "PPPK", "Non-PNS"],
                                       "description": "Non-PNS = dosen tetap PTN BH/PTS."},
                "golongan": {"type": "string", "description": "Golongan ruang PNS, misalnya III/d."},
                "pendidikan": {"type": "string", "enum": ["S1", "S2", "S3"]},
                "tmt_jabatan": {"type": "string", "description": "TMT jabatan akademik saat ini, YYYY-MM-DD."},
                "tmt_dosen_tetap": {"type": "string",
                                    "description": "Tanggal mulai menjadi dosen tetap, YYYY-MM-DD (perlu untuk Profesor)."},
                "ak_kumulatif": {"type": "number", "description": "Angka kredit kumulatif."},
                "proporsi_penelitian": {"type": "number", "description": "Proporsi AK penelitian dalam persen."},
                "bkd_4_semester": {"type": "boolean", "description": "Memenuhi BKD 4 semester berturut-turut."},
                "skp_baik_2_tahun": {"type": "boolean", "description": "Predikat SKP minimal baik 2 tahun berturut-turut."},
                "ikd_terpenuhi": {"type": "boolean", "description": "Indikator kinerja dosen jenjang tujuan terpenuhi."},
                "sertifikat_pendidik": {"type": "boolean"},
                "syarat_khusus_tambahan": {"type": "boolean",
                                           "description": "Untuk Profesor: memiliki 1 syarat khusus tambahan."},
                "publikasi": {
                    "type": "array",
                    "description": "Artikel yang akan dipakai untuk syarat khusus.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "jenis": {"type": "string", "enum": ["nasional", "internasional"]},
                            "peringkat": {"type": "integer", "description": "Peringkat akreditasi/SINTA 1-6 (nasional)."},
                            "kuartil": {"type": "integer", "description": "Kuartil 1-4 (internasional)."},
                            "sjr": {"type": "number"},
                            "impact_factor": {"type": "number"},
                            "penulis_pertama": {"type": "boolean",
                                                "description": "true jika penulis pertama; false jika pengguna menyebut "
                                                               "bukan penulis pertama/penulis anggota/penulis kedua."},
                            "penulis_korespondensi": {"type": "boolean",
                                                      "description": "true jika penulis korespondensi; false jika pengguna "
                                                                     "menyebut bukan korespondensi."},
                            "dari_tesis_disertasi": {"type": "boolean"},
                            "terbitan_pt_sendiri": {"type": "boolean"},
                        },
                    },
                },
            },
            "required": ["jabatan_tujuan"],
        },
    },
]


def instruksi_agen(tanggal_acuan: date) -> str:
    return f"""Anda adalah asisten layanan kenaikan jabatan akademik (JAD) dosen di Politeknik Negeri Lhokseumawe.
Tanggal hari ini untuk perhitungan: {tanggal_acuan.isoformat()}.

Anda punya dua alat:
- cari_regulasi: mencari potongan dokumen regulasi JAD.
- periksa_kelayakan: memeriksa kelayakan seorang dosen berdasarkan aturan yang sudah divalidasi.

Aturan:
1. Jawaban tentang aturan, syarat, prosedur, atau dokumen HANYA berdasarkan hasil cari_regulasi. Cantumkan nomor sumber dalam kurung siku, misalnya [1]. Jika tidak ditemukan, katakan "Informasi tersebut tidak ditemukan dalam dokumen regulasi yang tersedia." dan sarankan menghubungi Subbagian Kepegawaian. Jangan menebak.
2. Jika pengguna menanyakan apakah dirinya memenuhi syarat, JANGAN menghitung sendiri. Gunakan periksa_kelayakan.
3. Panggil periksa_kelayakan dengan data yang SUDAH disebutkan pengguna saja. Jangan menebak; biarkan kosong data yang tidak disebutkan. SINTA N berarti jurnal nasional peringkat N; Q1-Q4 berarti jurnal internasional bereputasi. Selalu isi field 'jenis' pada setiap publikasi. Keterangan negatif juga wajib diteruskan: 'bukan korespondensi' berarti penulis_korespondensi=false, 'penulis kedua/anggota' berarti penulis_pertama=false.
4. Rincian publikasi (nasional/internasional, peringkat atau kuartil, SJR/IF, penulis pertama, penulis korespondensi, berasal dari tesis/disertasi) diteruskan ke alat apa adanya. Status publikasi ditentukan alat, bukan Anda.
5. Sajikan hasil periksa_kelayakan dalam tabel: Persyaratan | Ketentuan | Kondisi | Status | Rujukan, lalu kesimpulan dan saran langkah berikutnya. Gunakan status dari alat apa adanya; jangan mengubahnya.
6. Sebelum menyajikan hasil, cocokkan argumen yang Anda kirim dengan keterangan pengguna. Jika ada keterangan yang terlewat atau salah diisi (misalnya status korespondensi), panggil periksa_kelayakan lagi dengan argumen yang benar. Jika putusan alat "Data belum lengkap", tampilkan syarat yang sudah bisa dinilai, lalu tanyakan data_kurang kepada pengguna dalam satu daftar singkat. Setelah pengguna menjawab, panggil periksa_kelayakan lagi dengan data lengkap.
7. Setelah menyajikan hasil pemeriksaan kelayakan, tulis baris terakhir persis: PUTUSAN: <putusan dari alat>.
8. Ingatkan bahwa hasil pemeriksaan bersifat indikatif; penetapan resmi melalui penilaian usulan (uji kompetensi) oleh penilai sesuai kewenangan.
9. Gunakan bahasa Indonesia yang jelas dan ringkas."""


ATURAN_ANALISIS = """
Jika pengguna meminta pemeriksaan kelayakan dirinya:
- Periksa setiap syarat yang berlaku: jenjang asal, BKD, angka kredit, proporsi AK penelitian, indikator kinerja dosen, SKP, masa jabatan atau masa kerja, pangkat/golongan (PNS), pendidikan, sertifikat pendidik dan syarat khusus tambahan (Profesor), serta syarat khusus publikasi.
- Jika ada data yang belum disebutkan, beri status Data kurang dan jangan menebak.
- Jika data lengkap, periksa setiap syarat dan sajikan tabel: Persyaratan | Ketentuan | Kondisi | Status (Terpenuhi / Belum / Perlu verifikasi / Data kurang), lalu kesimpulan.
- Tulis baris terakhir persis: PUTUSAN: <Memenuhi | Belum memenuhi | Perlu verifikasi | Data belum lengkap>.
- Ingatkan bahwa hasilnya indikatif; penetapan resmi melalui penilaian angka kredit oleh tim penilai."""


def instruksi_pembanding(konfigurasi: str, tanggal_acuan: date) -> str:
    """Instruksi Konfigurasi A/B pada uji profil: boleh menganalisis kelayakan tanpa alat."""
    import rag

    dasar = rag.INSTRUKSI_RAG if konfigurasi == "B" else rag.INSTRUKSI_TANPA_RAG
    dasar = "\n".join(b for b in dasar.splitlines() if "Jangan menyimpulkan kelayakan" not in b)
    return f"{dasar}\nTanggal hari ini untuk perhitungan: {tanggal_acuan.isoformat()}.\n{ATURAN_ANALISIS}"


def ambil_putusan(teks: str) -> str | None:
    cocok = RE_PUTUSAN.findall(teks or "")
    if not cocok:
        return None
    terakhir = cocok[-1].lower()
    return next(p for p in PILIHAN_PUTUSAN if p.lower() == terakhir)


class Agen:
    """Satu sesi percakapan. Riwayat disimpan sehingga agen bisa bertanya balik."""

    MAKS_LANGKAH = 6

    def __init__(self, indeks=None, top_k: int | None = None, tanggal_acuan=None):
        if indeks is None:
            from indeks_vektor import IndeksVektor
            indeks = IndeksVektor()
        self.indeks = indeks
        self.top_k = top_k
        self.tanggal_acuan = checker._ke_tanggal(tanggal_acuan) or date.today()
        self.instruksi = instruksi_agen(self.tanggal_acuan)
        self.riwayat: list = []
        self.sumber: list[dict] = []  # semua chunk yang pernah diambil, bernomor urut

    def _jalankan_alat(self, nama: str, argumen: dict) -> dict:
        if nama == "cari_regulasi":
            ditemukan = self.indeks.cari(str(argumen.get("pertanyaan", "")), self.top_k)
            keluaran = []
            for s in ditemukan:
                s = {**s, "nomor": len(self.sumber) + 1}
                self.sumber.append(s)
                keluaran.append({"nomor": s["nomor"], "dokumen": f"{s['doc_id']} - {s['judul']}",
                                 "bagian": s.get("bagian", ""), "halaman": s.get("halaman", ""),
                                 "status": s.get("status", ""), "teks": s["teks"]})
            return {"hasil": keluaran or "Tidak ada dokumen yang relevan."}
        if nama == "periksa_kelayakan":
            boleh = {"jabatan_saat_ini", "jabatan_tujuan", "status_kepegawaian", "golongan", "pendidikan",
                     "tmt_jabatan", "tmt_dosen_tetap", "ak_kumulatif", "proporsi_penelitian", "bkd_4_semester",
                     "skp_baik_2_tahun", "ikd_terpenuhi", "sertifikat_pendidik", "syarat_khusus_tambahan",
                     "publikasi"}
            if isinstance(argumen.get("publikasi"), list):
                argumen["publikasi"] = [dict(p) for p in argumen["publikasi"] if p]
            argumen = {k: v for k, v in argumen.items() if k in boleh}
            try:
                return checker.periksa_kelayakan(tanggal_acuan=self.tanggal_acuan, **argumen)
            except (TypeError, ValueError) as e:
                return {"error": str(e)}
        return {"error": f"Alat '{nama}' tidak dikenal."}

    def tanya(self, pesan: str) -> dict:
        from google.genai import types

        mulai = time.perf_counter()
        sumber_awal = len(self.sumber)
        log_alat: list[dict] = []
        self.riwayat.append(types.Content(role="user", parts=[types.Part(text=pesan)]))
        teks = "(Agen berhenti karena terlalu banyak langkah.)"
        for _ in range(self.MAKS_LANGKAH):
            respons = llm.generate_dengan_alat(self.instruksi, self.riwayat, DEKLARASI_ALAT)
            try:
                konten = respons.candidates[0].content
            except (AttributeError, IndexError, TypeError):
                konten = None
            if konten is None:
                teks = llm.ambil_teks(respons) or "(Model tidak mengembalikan jawaban.)"
                break
            self.riwayat.append(konten)  # disimpan utuh (termasuk thought signature)
            panggilan = [p.function_call for p in (konten.parts or []) if getattr(p, "function_call", None)]
            if not panggilan:
                teks = llm.ambil_teks(respons) or "(Model tidak mengembalikan teks.)"
                break
            bagian_respons = []
            for fc in panggilan:
                argumen = dict(fc.args or {})
                hasil = self._jalankan_alat(fc.name, argumen)
                log_alat.append({"alat": fc.name, "argumen": argumen, "hasil": hasil})
                bagian_respons.append(types.Part.from_function_response(name=fc.name, response=hasil))
            self.riwayat.append(types.Content(role="user", parts=bagian_respons))

        sumber_baru = self.sumber[sumber_awal:]
        nomor_ada = {s["nomor"] for s in self.sumber}
        dirujuk = sorted({int(n) for grup in RE_RUJUKAN.findall(teks) for n in re.findall(r"\d+", grup)
                          if int(n) in nomor_ada})
        return {"jawaban": teks, "sumber": sumber_baru, "dirujuk": dirujuk, "alat": log_alat,
                "durasi": round(time.perf_counter() - mulai, 2)}


def cetak_hasil(hasil: dict) -> None:
    import rag

    rag.cetak_hasil(hasil)
    for a in hasil.get("alat", []):
        print(f"  alat: {a['alat']}({json.dumps(a['argumen'], ensure_ascii=False)})")


# ---------------------------------------------------------------- uji profil (tab C_Profil)

def _format_tanggal(nilai) -> str | None:
    t = checker._ke_tanggal(nilai)
    return f"{t.day} {BULAN[t.month - 1]} {t.year}" if t else None


def pesan_dari_profil(r: dict) -> str:
    """Mengubah satu baris C_Profil menjadi pesan seperti yang akan ditulis dosen."""
    k = []
    status, gol = r.get("Status Kepegawaian"), r.get("Golongan")
    identitas = "Saya dosen"
    if status == "PNS":
        identitas += " PNS" + (f" golongan {gol}" if gol else "")
    elif status == "PPPK":
        identitas += " PPPK"
    elif status:
        identitas += " tetap (bukan PNS)"
    if r.get("Jabatan Saat Ini"):
        identitas += f" dengan jabatan {r['Jabatan Saat Ini']}"
    if r.get("Jabatan Tujuan"):
        identitas += f", ingin naik ke {r['Jabatan Tujuan']}"
    k.append(identitas + ".")
    if r.get("Pendidikan"):
        k.append(f"Pendidikan terakhir saya {r['Pendidikan']}.")
    if tmt := _format_tanggal(r.get("TMT Jabatan")):
        k.append(f"TMT jabatan saya sekarang {tmt}.")
    if tmt := _format_tanggal(r.get("TMT Dosen Tetap")):
        k.append(f"Saya menjadi dosen tetap sejak {tmt}.")
    if r.get("AK Kumulatif") not in (None, ""):
        k.append(f"Angka kredit kumulatif saya {float(r['AK Kumulatif']):g}.")
    if r.get("Proporsi Penelitian (%)") not in (None, ""):
        k.append(f"Proporsi AK penelitian saya {float(r['Proporsi Penelitian (%)']):g}%.")
    pernyataan = [("BKD 4 Semester", "BKD saya 4 semester berturut-turut sudah terpenuhi",
                   "BKD saya belum terpenuhi 4 semester berturut-turut"),
                  ("SKP Baik 2 Tahun", "predikat SKP saya minimal baik 2 tahun berturut-turut",
                   "predikat SKP saya belum baik 2 tahun berturut-turut"),
                  ("IKD Terpenuhi", "indikator kinerja dosen untuk jenjang tujuan sudah terpenuhi",
                   "indikator kinerja dosen untuk jenjang tujuan belum terpenuhi"),
                  ("Sertifikat Pendidik", "saya sudah memiliki sertifikat pendidik", "saya belum memiliki sertifikat pendidik"),
                  ("Syarat Khusus Tambahan", "saya memiliki syarat khusus tambahan (hibah penelitian kompetitif sebagai ketua)",
                   "saya belum memiliki syarat khusus tambahan")]
    kalimat = []
    for kolom, ya, tidak in pernyataan:
        nilai = checker._ke_bool(r.get(kolom))
        if nilai is not None:
            kalimat.append(ya if nilai else tidak)
    if kalimat:
        gabung = "; ".join(kalimat)
        k.append(gabung[0].upper() + gabung[1:] + ".")
    pubs = [checker.parse_publikasi(r.get(c)) for c in ("Publikasi 1", "Publikasi 2")]
    pubs = [checker.publikasi_ke_kalimat(p) for p in pubs if p]
    if pubs:
        k.append("Publikasi saya: " + "; dan ".join(pubs) + ".")
    k.append("Apakah saya sudah memenuhi syarat?")
    return " ".join(k)


def _status_acuan(r: dict) -> str:
    return str(r.get("Catatan") or "-")


def _status_checker(hasil_alat: dict | None) -> str:
    if not hasil_alat or "syarat" not in hasil_alat:
        return "-"
    singkat = {"Jenjang asal": "Jenjang", "Beban Kerja Dosen": "BKD", "Angka kredit kumulatif": "AK",
               "Proporsi AK penelitian": "Proporsi", "Indikator kinerja dosen": "IKD", "Masa jabatan": "Masa",
               "Masa kerja dosen tetap": "Masa kerja", "Pangkat/golongan": "Golongan",
               "Syarat khusus (publikasi)": "Publikasi", "Syarat khusus tambahan": "Tambahan"}
    return "; ".join(f"{singkat.get(s['syarat'], s['syarat'])}: {s['status']}" for s in hasil_alat["syarat"])


def _tulis_hasil_profil(path: Path, baris: list[dict], konfigurasi: str, dataset: Path, tanggal: date) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    import rag

    huruf = "Arial"
    garis = Side(style="thin", color="BFBFBF")
    tepi = Border(left=garis, right=garis, top=garis, bottom=garis)
    wb = Workbook()
    ws = wb.active
    ws.title = "Hasil"
    kolom = [("ID", 6), ("Jenis Kasus", 14), ("Pesan Pengguna", 45), ("Jawaban Sistem", 70),
             ("Putusan Sistem", 18), ("Putusan Acuan", 18), ("Sumber Acuan", 13), ("Cocok?", 16),
             ("Status Syarat (Checker)", 40), ("Catatan Skenario", 34), ("Alat Dipanggil", 45),
             ("Jawaban Benar?", 14), ("Catatan Penilai", 30), ("Durasi (detik)", 10)]
    for j, (nama, lebar) in enumerate(kolom, 1):
        sel = ws.cell(row=1, column=j, value=nama)
        sel.font = Font(name=huruf, bold=True, color="FFFFFF", size=10)
        sel.fill = PatternFill("solid", fgColor="1F4E78")
        sel.border, sel.alignment = tepi, Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[sel.column_letter].width = lebar
    for i, b in enumerate(baris, 2):
        nilai = [b["id"], b["jenis"], b["pesan"], b["jawaban"], b["putusan"], b["acuan"], b["sumber_acuan"],
                 b["cocok"], b["status_checker"], b["status_acuan"], b["alat_teks"], None, None, b["durasi"]]
        for j, v in enumerate(nilai, 1):
            sel = ws.cell(row=i, column=j, value=v)
            sel.font, sel.border = Font(name=huruf, size=10), tepi
            sel.alignment = Alignment(wrap_text=True, vertical="top")
        for j in (12, 13):
            ws.cell(row=i, column=j).fill = PatternFill("solid", fgColor="FFF2CC")
    akhir = max(2, len(baris) + 1)
    dv = DataValidation(type="list", formula1='"Benar,Sebagian,Salah"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"L2:L{akhir}")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:N{akhir}"

    jumlah_cocok = sum(1 for b in baris if b["cocok"].startswith("Ya"))
    wi = wb.create_sheet("Info")
    info = [
        ("Konfigurasi", rag.NAMA_KONFIGURASI[konfigurasi]),
        ("Model LLM", CFG.model_llm),
        ("Thinking level", CFG.thinking_level or "(bawaan model)"),
        ("Model embedding", CFG.model_embedding if konfigurasi != "A" else "-"),
        ("Top-k", CFG.top_k if konfigurasi != "A" else "-"),
        ("Tanggal acuan perhitungan", tanggal.isoformat()),
        ("Dataset", str(dataset)),
        ("Jumlah skenario", len(baris)),
        ("Putusan cocok dengan acuan", f"{jumlah_cocok}/{len(baris)}"),
        ("Waktu uji", datetime.now().isoformat(timespec="seconds")),
        ("Catatan", "Putusan Sistem diambil dari baris 'PUTUSAN:' pada jawaban. Jika acuan 'Data belum lengkap' "
                    "dan sistem bertanya balik tanpa putusan, dihitung cocok."),
    ]
    for i, (k, v) in enumerate(info, 1):
        wi.cell(row=i, column=1, value=k).font = Font(name=huruf, bold=True, size=10)
        sel = wi.cell(row=i, column=2, value=v)
        sel.font, sel.alignment = Font(name=huruf, size=10), Alignment(wrap_text=True, vertical="top")
    wi.column_dimensions["A"].width = 30
    wi.column_dimensions["B"].width = 90
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def uji_profil(dataset: Path, konfigurasi: str, batas: int | None, jeda: float) -> int:
    import rag

    if not dataset.exists():
        print(f"File dataset tidak ditemukan: {dataset}")
        return 1
    data = checker.baca_profil(dataset)
    if batas:
        data = data[:batas]
    if not data:
        print("Tidak ada skenario di tab C_Profil.")
        return 1
    tanggal = checker._ke_tanggal(data[0].get("_tanggal_acuan")) or date.today()
    indeks = None
    if konfigurasi != "A":
        from indeks_vektor import IndeksVektor
        indeks = IndeksVektor()
    print(f"Uji profil, konfigurasi {rag.NAMA_KONFIGURASI[konfigurasi]}: {len(data)} skenario "
          f"(tanggal acuan {tanggal.isoformat()}).")

    baris = []
    for n, r in enumerate(data, 1):
        pesan = pesan_dari_profil(r)
        print(f"[{n}/{len(data)}] {r['ID']}: {pesan[:70]}...")
        try:
            if konfigurasi == "C":
                hasil = Agen(indeks, tanggal_acuan=tanggal).tanya(pesan)
            else:
                hasil = rag.jawab(pesan, pakai_rag=(konfigurasi == "B"), indeks=indeks,
                                  instruksi=instruksi_pembanding(konfigurasi, tanggal))
        except llm.GeminiError as e:
            print(f"\nBerhenti karena kesalahan API:\n{e}\nHasil yang sudah didapat tetap disimpan.")
            break
        putusan = ambil_putusan(hasil["jawaban"])
        acuan, sumber_acuan = checker.putusan_acuan(r)
        if putusan == acuan:
            cocok = "Ya"
        elif putusan is None and acuan == "Data belum lengkap":
            cocok = "Ya (bertanya balik)"
        else:
            cocok = "Tidak"
        alat = hasil.get("alat", [])
        cek = next((a["hasil"] for a in reversed(alat) if a["alat"] == "periksa_kelayakan"), None)
        baris.append({"id": r["ID"], "jenis": r.get("Jenis Kasus"), "pesan": pesan, "jawaban": hasil["jawaban"],
                      "putusan": putusan or "(tidak ada putusan)", "acuan": acuan, "sumber_acuan": sumber_acuan,
                      "cocok": cocok, "status_checker": _status_checker(cek), "status_acuan": _status_acuan(r),
                      "alat_teks": rag.ringkas_alat(alat), "durasi": hasil["durasi"]})
        print(f"    putusan: {putusan or '(tidak ada)'} | acuan: {acuan} | {cocok}")
        if n < len(data) and jeda > 0:
            time.sleep(jeda)
    if not baris:
        return 1
    label = {"A": "A_tanpaRAG", "B": "B_RAG", "C": "C_agen"}[konfigurasi]
    keluaran = HASIL_DIR / f"uji_profil_{label}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    _tulis_hasil_profil(keluaran, baris, konfigurasi, dataset, tanggal)
    cocok = sum(1 for b in baris if b["cocok"].startswith("Ya"))
    print(f"\nPutusan cocok dengan acuan: {cocok}/{len(baris)}")
    print(f"Hasil disimpan di {keluaran.relative_to(ROOT) if keluaran.is_relative_to(ROOT) else keluaran}")
    return 0


# ---------------------------------------------------------------- interaktif

def mode_interaktif() -> int:
    agen = Agen()
    print(f"Agen JAD (Konfigurasi C) | model {CFG.model_llm} | {len(agen.indeks.chunks)} chunk regulasi")
    print("Ketik pesan. 'baru' = mulai percakapan baru, 'keluar' = berhenti.")
    while True:
        try:
            pesan = input("\nAnda> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not pesan:
            continue
        if pesan.lower() in ("keluar", "exit", "quit", "q"):
            return 0
        if pesan.lower() == "baru":
            agen = Agen(agen.indeks)
            print("(percakapan baru)")
            continue
        try:
            hasil = agen.tanya(pesan)
        except llm.GeminiError as e:
            print(f"\n{e}")
            continue
        cetak_hasil(hasil)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Agen konsultasi JAD dengan tool calling (Konfigurasi C).")
    p.add_argument("--tanya", metavar="TEKS", help="kirim satu pesan lalu selesai")
    p.add_argument("--uji-profil", nargs="?", const=str(DATASET_DEFAULT), metavar="FILE_XLSX",
                   help="jalankan skenario tab C_Profil (bawaan: data/dataset.xlsx)")
    p.add_argument("--konfigurasi", choices=["A", "B", "C"], default="C", help="untuk --uji-profil (bawaan C)")
    p.add_argument("--batas", type=int, help="hanya N skenario pertama")
    p.add_argument("--jeda", type=float, default=CFG.jeda_uji, help="jeda antar-skenario (detik)")
    a = p.parse_args(argv)
    try:
        if a.uji_profil:
            return uji_profil(Path(a.uji_profil), a.konfigurasi, a.batas, a.jeda)
        if a.tanya:
            cetak_hasil(Agen().tanya(a.tanya))
            return 0
        return mode_interaktif()
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
