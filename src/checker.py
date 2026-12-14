"""Tahap 5: Eligibility Checker kenaikan jabatan akademik dosen (satu jenjang).

Aturan dibaca dari data/aturan_jad.json, yang disusun dari Kepmendiktisaintek 39/M/KEP/2026
(bagian D.1, D.2, D.5, D.10). Syarat yang diperiksa:
  jenjang asal, BKD 4 semester, angka kredit (pilihan AK), proporsi AK penelitian, indikator
  kinerja dosen (IKD), SKP minimal baik 2 tahun, masa jabatan / masa kerja dosen tetap,
  pangkat/golongan (khusus PNS), pendidikan, sertifikat pendidik (Profesor), syarat khusus
  publikasi (Tabel 4-6), dan syarat khusus tambahan (Profesor).
Uji kompetensi dan evaluasi rekam jejak dinilai dalam proses penilaian usulan, bukan oleh checker.

Pemakaian:
  python src/checker.py --uji          membandingkan checker dengan tab C_Profil di dataset.xlsx
  python src/checker.py --contoh       contoh pemeriksaan satu dosen
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

from config import DATASET_DEFAULT, ROOT

FILE_ATURAN = ROOT / "data" / "aturan_jad.json"
TINGKAT_PENDIDIKAN = {"S1": 1, "D4": 1, "S2": 2, "MAGISTER": 2, "S3": 3, "DOKTOR": 3}
PERINGATAN = ("Hasil ini indikatif berdasarkan data yang diberikan. Penetapan resmi dilakukan melalui "
              "penilaian usulan (uji kompetensi) oleh penilai/asesor sesuai kewenangan.")

# Kriteria syarat khusus publikasi per jenjang (Juknis Tabel 4, 5, 6)
KRITERIA = {
    "lektor": {"kuartil_maks": 4, "sjr_min": 0.1, "if_min": 0.05, "peringkat_maks": 4, "peran": "pertama"},
    "lektor_kepala": {"kuartil_maks": 3, "sjr_min": 0.2, "if_min": 0.05, "peringkat_maks": 2,
                      "peran": "pertama_dan_korespondensi"},
    "profesor_1": {"kuartil_maks": 2, "sjr_min": 0.25, "if_min": 0.05, "peringkat_maks": None,
                   "peran": "pertama_dan_korespondensi"},
    "profesor_2": {"kuartil_maks": 3, "sjr_min": 0.2, "if_min": 0.05, "peringkat_maks": 1,
                   "peran": "pertama_atau_korespondensi"},
}


def muat_aturan(path: Path = FILE_ATURAN) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------- konversi nilai

def _ke_tanggal(nilai) -> date | None:
    if nilai is None or nilai == "":
        return None
    if isinstance(nilai, datetime):
        return nilai.date()
    if isinstance(nilai, date):
        return nilai
    teks = str(nilai).strip()
    for pola in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(teks, pola).date()
        except ValueError:
            continue
    raise ValueError(f"Format tanggal tidak dikenali: {teks!r} (pakai YYYY-MM-DD)")


def _ke_bool(nilai) -> bool | None:
    if nilai is None or nilai == "":
        return None
    if isinstance(nilai, bool):
        return nilai
    teks = str(nilai).strip().lower()
    if teks in ("ya", "y", "yes", "true", "1", "sudah", "memenuhi", "terpenuhi"):
        return True
    if teks in ("tidak", "t", "no", "false", "0", "belum"):
        return False
    return None


def _ke_angka(nilai) -> float | None:
    if nilai is None or nilai == "":
        return None
    if isinstance(nilai, (int, float)):
        return float(nilai)
    teks = str(nilai).strip().replace("%", "").replace(",", ".")
    try:
        return float(teks)
    except ValueError:
        return None


def _selisih_bulan(awal: date, akhir: date) -> int:
    return (akhir.year - awal.year) * 12 + akhir.month - awal.month - (1 if akhir.day < awal.day else 0)


def _cari_kunci(nama, pilihan) -> str | None:
    if not nama:
        return None
    for p in pilihan:
        if p.lower() == str(nama).strip().lower():
            return p
    return None


# ---------------------------------------------------------------- publikasi

def parse_publikasi(teks: str) -> dict | None:
    """Mengubah teks seperti 'nasional; peringkat 2; pertama; korespondensi' menjadi data publikasi."""
    if not teks or not str(teks).strip():
        return None
    s = str(teks).lower()
    p: dict = {"jenis": None, "peringkat": None, "kuartil": None, "sjr": None, "impact_factor": None,
               "penulis_pertama": None, "penulis_korespondensi": None,
               "dari_tesis_disertasi": None, "terbitan_pt_sendiri": None, "penulis_tunggal": None}
    if "internasional" in s:
        p["jenis"] = "internasional"
    elif "nasional" in s:
        p["jenis"] = "nasional"
    if m := re.search(r"(?:peringkat|sinta)\s*(\d)", s):
        p["peringkat"] = int(m.group(1))
    if m := re.search(r"\bq\s*([1-4])\b", s):
        p["kuartil"] = int(m.group(1))
    if m := re.search(r"sjr\s*([\d.,]+)", s):
        p["sjr"] = _ke_angka(m.group(1))
    if m := re.search(r"\bif\s*([\d.,]+)", s):
        p["impact_factor"] = _ke_angka(m.group(1))
    if "bukan pertama" in s or "bukan penulis pertama" in s:
        p["penulis_pertama"] = False
    elif "pertama" in s:
        p["penulis_pertama"] = True
    if "bukan korespondensi" in s or "bukan penulis korespondensi" in s:
        p["penulis_korespondensi"] = False
    elif "korespondensi" in s:
        p["penulis_korespondensi"] = True
    if "anggota" in s:
        p["penulis_pertama"] = p["penulis_pertama"] if p["penulis_pertama"] is not None else False
    if "tesis" in s or "disertasi" in s:
        p["dari_tesis_disertasi"] = "bukan dari tesis" not in s and "bukan dari disertasi" not in s
    if "pt sendiri" in s or "perguruan tinggi sendiri" in s:
        p["terbitan_pt_sendiri"] = "bukan terbitan" not in s
    if "tunggal" in s:
        p["penulis_tunggal"] = True
    return p


def publikasi_ke_kalimat(p: dict) -> str:
    """Kalimat alami untuk satu publikasi (dipakai saat menyusun pesan uji)."""
    if p.get("jenis") == "nasional":
        jurnal = "jurnal nasional terakreditasi" + (f" peringkat {p['peringkat']} (SINTA {p['peringkat']})"
                                                     if p.get("peringkat") else "")
    elif p.get("jenis") == "internasional":
        jurnal = "jurnal internasional bereputasi" + (f" Q{p['kuartil']}" if p.get("kuartil") else "")
        metrik = [f"SJR {p['sjr']:g}" if p.get("sjr") is not None else "",
                  f"IF {p['impact_factor']:g}" if p.get("impact_factor") is not None else ""]
        metrik = ", ".join(m for m in metrik if m)
        jurnal += f" ({metrik})" if metrik else ""
    else:
        jurnal = "jurnal"
    pertama, koresp = p.get("penulis_pertama"), p.get("penulis_korespondensi")
    if p.get("penulis_tunggal"):
        peran = "sebagai penulis tunggal"
    elif pertama and koresp:
        peran = "sebagai penulis pertama sekaligus korespondensi"
    elif pertama and koresp is False:
        peran = "sebagai penulis pertama, tetapi bukan penulis korespondensi"
    elif pertama:
        peran = "sebagai penulis pertama"
    elif koresp:
        peran = "sebagai penulis korespondensi (bukan penulis pertama)"
    elif pertama is False:
        peran = "sebagai penulis anggota"
    else:
        peran = ""
    tambahan = []
    if p.get("dari_tesis_disertasi"):
        tambahan.append("artikel ini berasal dari tesis/disertasi saya")
    if p.get("terbitan_pt_sendiri"):
        tambahan.append("jurnalnya diterbitkan kampus saya sendiri")
    kalimat = f"1 artikel di {jurnal} {peran}".strip()
    return kalimat + (f" ({'; '.join(tambahan)})" if tambahan else "")


def _cek_artikel(p: dict, k: dict) -> tuple[str, str]:
    """Menilai satu artikel terhadap satu kriteria. Mengembalikan (status, alasan)."""
    if p.get("penulis_tunggal"):
        return "Belum", "penulis tunggal tidak dapat dipakai untuk syarat khusus"
    if p.get("dari_tesis_disertasi"):
        return "Belum", "artikel dari tesis/disertasi tidak dapat dipakai untuk syarat khusus"
    if p.get("terbitan_pt_sendiri"):
        return "Belum", "artikel terbitan perguruan tinggi sendiri tidak dapat dipakai untuk syarat khusus"
    ragu = []
    jenis = p.get("jenis")
    if jenis == "nasional":
        if k["peringkat_maks"] is None:
            return "Belum", "jenjang ini mensyaratkan jurnal internasional bereputasi"
        if p.get("peringkat") is None:
            ragu.append("peringkat akreditasi belum disebutkan")
        elif p["peringkat"] > k["peringkat_maks"]:
            return "Belum", f"peringkat {p['peringkat']} di bawah minimal peringkat {k['peringkat_maks']}"
    elif jenis == "internasional":
        if p.get("kuartil") is None:
            ragu.append("kuartil jurnal belum disebutkan")
        elif p["kuartil"] > k["kuartil_maks"]:
            return "Belum", f"Q{p['kuartil']} di bawah minimal Q{k['kuartil_maks']}"
        sjr, imf = p.get("sjr"), p.get("impact_factor")
        if not ((sjr is not None and sjr > k["sjr_min"]) or (imf is not None and imf > k["if_min"])):
            if sjr is not None and imf is not None:
                return "Belum", f"SJR harus > {k['sjr_min']:g} atau IF > {k['if_min']:g}"
            ragu.append(f"SJR > {k['sjr_min']:g} atau IF > {k['if_min']:g} belum dapat dipastikan")
    else:
        ragu.append("jenis jurnal (nasional/internasional) belum jelas")

    pertama, koresp = p.get("penulis_pertama"), p.get("penulis_korespondensi")
    peran = k["peran"]
    if peran == "pertama":
        if pertama is False:
            return "Belum", "harus sebagai penulis pertama"
        if pertama is None:
            ragu.append("peran penulis belum disebutkan")
    elif peran == "pertama_dan_korespondensi":
        if pertama is False or koresp is False:
            return "Belum", "harus sebagai penulis pertama sekaligus korespondensi"
        if pertama is None or koresp is None:
            ragu.append("status penulis pertama dan korespondensi belum lengkap")
    else:  # pertama_atau_korespondensi
        if pertama is False and koresp is False:
            return "Belum", "harus sebagai penulis pertama atau korespondensi"
        if not (pertama or koresp):
            ragu.append("peran penulis belum disebutkan")
    if ragu:
        return "Perlu verifikasi", "; ".join(ragu)
    return "Terpenuhi", "sesuai kriteria"


def _gabung_status(daftar: list[str]) -> str:
    if "Terpenuhi" in daftar:
        return "Terpenuhi"
    if "Perlu verifikasi" in daftar:
        return "Perlu verifikasi"
    return "Belum"


def _cek_syarat_khusus(publikasi: list[dict], jenis: str) -> tuple[str, str]:
    if not publikasi:
        return "Data kurang", "belum ada keterangan publikasi"
    if jenis in ("lektor", "lektor_kepala"):
        hasil = [_cek_artikel(p, KRITERIA[jenis]) for p in publikasi]
        status = _gabung_status([h[0] for h in hasil])
        alasan = "; ".join(f"artikel {i + 1}: {h[1]}" for i, h in enumerate(hasil))
        return status, alasan
    # Profesor: dua artikel berbeda, satu memenuhi kriteria 1 dan satu memenuhi kriteria 2
    if len(publikasi) < 2:
        a = _cek_artikel(publikasi[0], KRITERIA["profesor_1"])
        return "Belum", f"diperlukan 2 publikasi; artikel 1 (kriteria pertama): {a[1]}"
    terbaik, alasan = "Belum", ""
    peringkat = {"Terpenuhi": 2, "Perlu verifikasi": 1, "Belum": 0}
    for i, p1 in enumerate(publikasi):
        for j, p2 in enumerate(publikasi):
            if i == j:
                continue
            s1, r1 = _cek_artikel(p1, KRITERIA["profesor_1"])
            s2, r2 = _cek_artikel(p2, KRITERIA["profesor_2"])
            gabung = min((s1, s2), key=lambda s: peringkat[s])
            if peringkat[gabung] > peringkat[terbaik] or not alasan:
                terbaik = gabung
                alasan = f"artikel {i + 1} (kriteria Q2): {r1}; artikel {j + 1} (kriteria kedua): {r2}"
    return terbaik, alasan


# ---------------------------------------------------------------- pemeriksaan utama

def periksa_kelayakan(jabatan_tujuan: str, jabatan_saat_ini: str | None = None,
                      status_kepegawaian: str | None = None, golongan: str | None = None,
                      pendidikan: str | None = None, tmt_jabatan=None, tmt_dosen_tetap=None,
                      ak_kumulatif=None, proporsi_penelitian=None, bkd_4_semester=None,
                      skp_baik_2_tahun=None, ikd_terpenuhi=None, sertifikat_pendidik=None,
                      syarat_khusus_tambahan=None, publikasi: list | None = None,
                      tanggal_acuan=None, aturan: dict | None = None) -> dict:
    aturan = aturan or muat_aturan()
    tujuan = _cari_kunci(jabatan_tujuan, aturan["jenjang"])
    if tujuan is None:
        return {"error": f"Jabatan tujuan '{jabatan_tujuan}' tidak dikenal. "
                         f"Pilihan: {', '.join(aturan['jenjang'])}."}
    sj = aturan["jenjang"][tujuan]
    ruj = sj.get("rujukan", {})
    acuan = _ke_tanggal(tanggal_acuan) or date.today()
    hasil: list[dict] = []
    catatan: list[str] = []

    def tambah(syarat, ketentuan, kondisi, status, rujukan=""):
        hasil.append({"syarat": syarat, "ketentuan": ketentuan, "kondisi": kondisi,
                      "status": status, "rujukan": rujukan})

    def cek_bool(nilai, syarat, ketentuan, rujukan):
        b = _ke_bool(nilai)
        tambah(syarat, ketentuan, {True: "ya", False: "tidak", None: "-"}[b],
               {True: "Terpenuhi", False: "Belum", None: "Data kurang"}[b], rujukan)

    # 1. Jenjang asal
    urutan = aturan["urutan_jabatan"]
    asal = _cari_kunci(jabatan_saat_ini, urutan)
    if asal is None:
        tambah("Jenjang asal", f"satu jenjang di bawah {tujuan}", jabatan_saat_ini or "-", "Data kurang")
    elif urutan.index(tujuan) == urutan.index(asal) + 1:
        tambah("Jenjang asal", f"satu jenjang di bawah {tujuan}", asal, "Terpenuhi")
    else:
        tambah("Jenjang asal", f"satu jenjang di bawah {tujuan}", asal, "Perlu verifikasi", "Juknis D.6")
        catatan.append("Kenaikan dua jenjang hanya untuk dosen berprestasi/berdedikasi luar biasa dengan "
                       "syarat khusus tersendiri (Juknis D.6-D.7); tidak diperiksa oleh checker ini.")

    # 2. BKD
    cek_bool(bkd_4_semester, "Beban Kerja Dosen", "memenuhi BKD 4 semester berturut-turut", ruj.get("umum", ""))

    # 3. Angka kredit
    pilihan = sj["pilihan_ak"]
    ak = _ke_angka(ak_kumulatif)
    ketentuan_ak = "pilihan AK " + " / ".join(str(x) for x in pilihan)
    if ak is None:
        tambah("Angka kredit kumulatif", ketentuan_ak, "-", "Data kurang", ruj.get("ak", ""))
    elif ak >= min(pilihan):
        tercapai = max(x for x in pilihan if ak >= x)
        tambah("Angka kredit kumulatif", ketentuan_ak, f"{ak:g} (mencapai AK {tercapai})", "Terpenuhi",
               ruj.get("ak", ""))
    else:
        tambah("Angka kredit kumulatif", ketentuan_ak, f"{ak:g}", "Belum", ruj.get("ak", ""))
        catatan.append(f"Angka kredit kurang {min(pilihan) - ak:g} untuk mencapai AK {min(pilihan)}.")

    # 4. Proporsi AK penelitian
    prop, prop_min = _ke_angka(proporsi_penelitian), sj["proporsi_penelitian_min"]
    if prop is None:
        tambah("Proporsi AK penelitian", f"minimal {prop_min}%", "-", "Data kurang", ruj.get("proporsi", ""))
    else:
        tambah("Proporsi AK penelitian", f"minimal {prop_min}%", f"{prop:g}%",
               "Terpenuhi" if prop >= prop_min else "Belum", ruj.get("proporsi", ""))

    # 5. IKD dan SKP
    cek_bool(ikd_terpenuhi, "Indikator kinerja dosen", f"memenuhi IKD jenjang {tujuan}", ruj.get("umum", ""))
    cek_bool(skp_baik_2_tahun, "SKP", "predikat minimal baik 2 tahun berturut-turut", ruj.get("umum", ""))

    # 6. Masa jabatan atau masa kerja dosen tetap
    if sj.get("masa_jabatan_min_bulan"):
        minimal = sj["masa_jabatan_min_bulan"]
        try:
            tmt = _ke_tanggal(tmt_jabatan)
        except ValueError as e:
            tmt, _ = None, catatan.append(str(e))
        if tmt is None:
            tambah("Masa jabatan", f"minimal {minimal} bulan dalam jabatan {asal or 'saat ini'}", "-",
                   "Data kurang", ruj.get("pangkat_masa", ""))
        else:
            bulan = _selisih_bulan(tmt, acuan)
            tambah("Masa jabatan", f"minimal {minimal} bulan dalam jabatan {asal or 'saat ini'}",
                   f"{bulan} bulan (TMT {tmt.isoformat()}, s.d. {acuan.isoformat()})",
                   "Terpenuhi" if bulan >= minimal else "Belum", ruj.get("pangkat_masa", ""))
    if sj.get("masa_kerja_dosen_min_bulan"):
        minimal = sj["masa_kerja_dosen_min_bulan"]
        try:
            tmt = _ke_tanggal(tmt_dosen_tetap)
        except ValueError as e:
            tmt, _ = None, catatan.append(str(e))
        if tmt is None:
            tambah("Masa kerja dosen tetap", f"minimal {minimal // 12} tahun", "-", "Data kurang",
                   ruj.get("pangkat_masa", ""))
        else:
            bulan = _selisih_bulan(tmt, acuan)
            tambah("Masa kerja dosen tetap", f"minimal {minimal // 12} tahun",
                   f"{bulan // 12} tahun {bulan % 12} bulan (sejak {tmt.isoformat()})",
                   "Terpenuhi" if bulan >= minimal else "Belum", ruj.get("pangkat_masa", ""))

    # 7. Pangkat/golongan (khusus PNS)
    status_peg = str(status_kepegawaian or "").strip().upper()
    gol_min = sj["golongan_min_pns"]
    if not status_peg:
        tambah("Pangkat/golongan", f"PNS minimal {gol_min}", "-", "Data kurang", ruj.get("pangkat_masa", ""))
    elif status_peg == "PNS":
        urut_gol = [g.upper() for g in aturan["urutan_golongan"]]
        gol = str(golongan or "").strip().upper().replace(" ", "")
        if gol not in urut_gol:
            tambah("Pangkat/golongan", f"PNS minimal {gol_min}", golongan or "-", "Data kurang",
                   ruj.get("pangkat_masa", ""))
        else:
            tampil = aturan["urutan_golongan"][urut_gol.index(gol)]
            tambah("Pangkat/golongan", f"PNS minimal {gol_min}", tampil,
                   "Terpenuhi" if urut_gol.index(gol) >= urut_gol.index(gol_min.upper()) else "Belum",
                   ruj.get("pangkat_masa", ""))
    elif status_peg == "PPPK":
        tambah("Pangkat/golongan", f"PNS minimal {gol_min}", "PPPK", "Perlu verifikasi", ruj.get("pangkat_masa", ""))
        catatan.append("Juknis mengatur syarat pangkat untuk Dosen PNS dan Dosen tetap PTN BH/PTS; "
                       "ketentuan untuk dosen PPPK perlu dikonfirmasi ke Subbagian Kepegawaian.")
    else:
        tambah("Pangkat/golongan", "hanya untuk Dosen PNS", "non-PNS", "Tidak berlaku", ruj.get("pangkat_masa", ""))

    # 8. Pendidikan
    pend_min = sj["pendidikan_minimal"]
    tingkat = TINGKAT_PENDIDIKAN.get(str(pendidikan or "").strip().upper())
    if tingkat is None:
        tambah("Pendidikan", f"minimal {pend_min}", pendidikan or "-", "Data kurang", ruj.get("pendidikan", ""))
    else:
        tambah("Pendidikan", f"minimal {pend_min}", str(pendidikan),
               "Terpenuhi" if tingkat >= TINGKAT_PENDIDIKAN[pend_min] else "Belum", ruj.get("pendidikan", ""))

    # 9. Sertifikat pendidik dan syarat khusus tambahan (Profesor)
    if sj.get("perlu_sertifikat_pendidik"):
        cek_bool(sertifikat_pendidik, "Sertifikat pendidik", "memiliki sertifikat pendidik", ruj.get("umum", ""))

    # 10. Syarat khusus publikasi
    daftar_pub = [p for p in (publikasi or []) if p]
    daftar_pub = [parse_publikasi(p) if isinstance(p, str) else dict(p) for p in daftar_pub]
    daftar_pub = [p for p in daftar_pub if p]
    for p in daftar_pub:  # jenis jurnal disimpulkan bila tidak disebut: peringkat -> nasional, kuartil -> internasional
        if not p.get("jenis"):
            if p.get("peringkat") is not None:
                p["jenis"] = "nasional"
            elif p.get("kuartil") is not None:
                p["jenis"] = "internasional"
    status_pub, alasan_pub = _cek_syarat_khusus(daftar_pub, sj["syarat_khusus"])
    tambah("Syarat khusus (publikasi)", sj["uraian_syarat_khusus"],
           alasan_pub if daftar_pub else "-", status_pub, ruj.get("syarat_khusus", ""))
    if daftar_pub and not all(p.get("dari_tesis_disertasi") is False for p in daftar_pub):
        catatan.append("Pastikan artikel syarat khusus bukan dari tesis/disertasi atau bimbingan mahasiswa, "
                       "bukan penulis tunggal, tidak diterbitkan perguruan tinggi sendiri, dan terbit saat "
                       "menduduki jabatan terakhir (Juknis D.5).")
    if sj.get("perlu_syarat_khusus_tambahan"):
        cek_bool(syarat_khusus_tambahan, "Syarat khusus tambahan",
                 "1 dari 5 syarat khusus tambahan (hibah kompetitif, promotor/penguji doktor, reviewer, PIC kerja sama)",
                 ruj.get("syarat_khusus", ""))

    catatan.append("Lulus uji kompetensi dinilai melalui proses penilaian usulan (Juknis D.11).")
    if tujuan == "Profesor":
        catatan.append("Rekam jejak akademik dan nonakademik dievaluasi secara holistik oleh Kementerian.")

    # Putusan
    status = [h["status"] for h in hasil if h["status"] != "Tidak berlaku"]
    if "Belum" in status:
        putusan = "Belum memenuhi"
    elif "Data kurang" in status:
        putusan = "Data belum lengkap"
    elif "Perlu verifikasi" in status:
        putusan = "Perlu verifikasi"
    else:
        putusan = "Memenuhi"
    return {
        "jabatan_tujuan": tujuan,
        "syarat": hasil,
        "putusan": putusan,
        "data_kurang": [h["syarat"] for h in hasil if h["status"] == "Data kurang"],
        "belum_terpenuhi": [h["syarat"] for h in hasil if h["status"] == "Belum"],
        "catatan": catatan,
        "sumber_aturan": aturan.get("sumber", ""),
        "peringatan": PERINGATAN,
    }


def cetak(hasil: dict) -> None:
    if "error" in hasil:
        print(hasil["error"])
        return
    print(f"\nPemeriksaan kenaikan ke {hasil['jabatan_tujuan']}")
    for h in hasil["syarat"]:
        print(f"  - {h['syarat']:<27} {h['status']:<17} | {h['kondisi']}")
    print(f"PUTUSAN: {hasil['putusan']}")
    for c in hasil["catatan"]:
        print(f"  catatan: {c}")


# ---------------------------------------------------------------- dataset

def baca_profil(path: Path) -> list[dict]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    if "C_Profil" not in wb.sheetnames:
        raise ValueError(f"Tab 'C_Profil' tidak ditemukan di {path.name}.")
    baris = list(wb["C_Profil"].iter_rows(values_only=True))
    tanggal = wb["Aturan"]["B1"].value if "Aturan" in wb.sheetnames else None
    wb.close()
    kepala = [str(h).strip() if h is not None else "" for h in baris[0]]
    data = []
    for r in baris[1:]:
        rekam = {k: (r[i] if i < len(r) else None) for i, k in enumerate(kepala) if k}
        if rekam.get("ID"):
            rekam["_tanggal_acuan"] = tanggal
            data.append(rekam)
    return data


def argumen_dari_profil(r: dict) -> dict:
    """Satu baris C_Profil -> argumen periksa_kelayakan."""
    return {
        "jabatan_tujuan": r.get("Jabatan Tujuan"),
        "jabatan_saat_ini": r.get("Jabatan Saat Ini"),
        "status_kepegawaian": r.get("Status Kepegawaian"),
        "golongan": r.get("Golongan"),
        "pendidikan": r.get("Pendidikan"),
        "tmt_jabatan": r.get("TMT Jabatan"),
        "tmt_dosen_tetap": r.get("TMT Dosen Tetap"),
        "ak_kumulatif": r.get("AK Kumulatif"),
        "proporsi_penelitian": r.get("Proporsi Penelitian (%)"),
        "bkd_4_semester": r.get("BKD 4 Semester"),
        "skp_baik_2_tahun": r.get("SKP Baik 2 Tahun"),
        "ikd_terpenuhi": r.get("IKD Terpenuhi"),
        "sertifikat_pendidik": r.get("Sertifikat Pendidik"),
        "syarat_khusus_tambahan": r.get("Syarat Khusus Tambahan"),
        "publikasi": [r.get("Publikasi 1"), r.get("Publikasi 2")],
    }


def putusan_acuan(rekam: dict) -> tuple[str, str]:
    """Putusan Ahli bila sudah diisi validator; jika belum, Putusan Bantu."""
    if rekam.get("Putusan Ahli"):
        return str(rekam["Putusan Ahli"]), "Putusan Ahli"
    return str(rekam.get("Putusan Bantu") or ""), "Putusan Bantu"


def mode_uji(path: Path) -> int:
    data = baca_profil(path)
    aturan = muat_aturan()
    cocok = 0
    print(f"Membandingkan checker dengan tab C_Profil ({len(data)} skenario):")
    for r in data:
        h = periksa_kelayakan(tanggal_acuan=r["_tanggal_acuan"], aturan=aturan, **argumen_dari_profil(r))
        acuan, sumber = putusan_acuan(r)
        sama = h.get("putusan") == acuan
        cocok += sama
        print(f"  {r['ID']:<5} checker: {h.get('putusan', h.get('error')):<19} acuan ({sumber}): {acuan:<19}"
              f" {'OK' if sama else 'BEDA'}")
        if not sama:
            for s in h.get("syarat", []):
                if s["status"] not in ("Terpenuhi", "Tidak berlaku"):
                    print(f"        {s['syarat']}: {s['status']} ({s['kondisi']})")
    print(f"Kecocokan: {cocok}/{len(data)}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Eligibility Checker kenaikan jabatan akademik dosen.")
    p.add_argument("--uji", nargs="?", const=str(DATASET_DEFAULT), metavar="FILE_XLSX",
                   help="bandingkan dengan tab C_Profil (bawaan: data/dataset.xlsx)")
    p.add_argument("--contoh", action="store_true", help="tampilkan contoh pemeriksaan")
    a = p.parse_args(argv)
    if a.uji:
        return mode_uji(Path(a.uji))
    cetak(periksa_kelayakan(
        "Lektor Kepala", "Lektor", "PNS", "III/d", "S2", "2023-03-01", None, 420, 45, True, True, True,
        publikasi=["nasional; peringkat 2; pertama; korespondensi"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
