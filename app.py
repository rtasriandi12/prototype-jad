"""Antarmuka web Asisten Layanan JAD (Konfigurasi C: Gemini + RAG + Tool Calling + Eligibility Checker).

Menjalankan:
  streamlit run app.py                                   hanya di komputer ini
  streamlit run app.py --server.address 0.0.0.0          bisa dibuka komputer lain di jaringan kantor
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import llm  # noqa: E402
from agent import Agen  # noqa: E402
from config import CFG, HASIL_DIR  # noqa: E402

st.set_page_config(page_title="Asisten Layanan JAD", page_icon="🎓", layout="centered")

SAPAAN = ("Halo! Saya asisten layanan kenaikan jabatan akademik dosen. Anda bisa bertanya tentang "
          "**syarat, prosedur, dan dokumen** kenaikan jabatan, atau meminta **pemeriksaan kelayakan** "
          "dengan menyebutkan jabatan, TMT, angka kredit, pendidikan, dan publikasi Anda.")
CONTOH = [
    "Apa saja syarat kenaikan jabatan ke Lektor Kepala?",
    "Dokumen apa yang harus disiapkan untuk usul kenaikan jabatan?",
    "Saya Lektor, ingin naik ke Lektor Kepala. Apakah saya sudah memenuhi syarat?",
]


# ---------------------------------------------------------------- sumber daya bersama

@st.cache_resource(show_spinner="Memuat indeks regulasi...")
def muat_indeks():
    from indeks_vektor import IndeksVektor
    return IndeksVektor()


def catat(nama_file: str, data: dict) -> None:
    HASIL_DIR.mkdir(parents=True, exist_ok=True)
    with open(HASIL_DIR / nama_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, default=str) + "\n")


# ---------------------------------------------------------------- akses (opsional)

def cek_akses() -> bool:
    sandi = os.getenv("APP_PASSWORD", "").strip()
    if not sandi or st.session_state.get("boleh_masuk"):
        return True
    st.title("🎓 Asisten Layanan JAD")
    isian = st.text_input("Kata sandi akses", type="password")
    if st.button("Masuk"):
        if isian == sandi:
            st.session_state.boleh_masuk = True
            st.rerun()
        st.error("Kata sandi salah.")
    return False


# ---------------------------------------------------------------- tampilan

def tampilkan_detail(pesan: dict) -> None:
    hasil = pesan.get("hasil") or {}
    sumber, alat = hasil.get("sumber") or [], hasil.get("alat") or []
    if not (sumber or alat) or not st.session_state.get("detail", True):
        return
    with st.expander(f"Rujukan dan proses ({len(sumber)} sumber, {len(alat)} langkah alat)"):
        for s in sumber:
            tanda = " ✅ dirujuk" if s.get("nomor") in hasil.get("dirujuk", []) else ""
            judul = f"**[{s.get('nomor')}] {s['doc_id']} – {s['judul']}**{tanda}"
            rincian = " | ".join(x for x in (s.get("bagian"), f"hal. {s['halaman']}" if s.get("halaman") else "",
                                              f"skor {s['skor']:.3f}") if x)
            st.markdown(f"{judul}  \n{rincian}")
            st.caption(s["teks"][:600] + ("…" if len(s["teks"]) > 600 else ""))
        for a in alat:
            st.markdown(f"🔧 `{a['alat']}`")
            st.json(a["argumen"], expanded=False)


def proses(pesan_pengguna: str) -> None:
    st.session_state.riwayat.append({"peran": "user", "teks": pesan_pengguna})
    with st.chat_message("user"):
        st.markdown(pesan_pengguna)
    with st.chat_message("assistant"):
        with st.spinner("Mencari regulasi dan menyusun jawaban..."):
            try:
                hasil = st.session_state.agen.tanya(pesan_pengguna)
                teks = hasil["jawaban"]
            except llm.GeminiError as e:
                hasil, teks = None, f"⚠️ Maaf, layanan AI sedang bermasalah.\n\n```\n{e}\n```"
        st.markdown(teks)
    pesan = {"peran": "assistant", "teks": teks, "hasil": hasil, "id": len(st.session_state.riwayat)}
    st.session_state.riwayat.append(pesan)
    catat("log_aplikasi.jsonl", {
        "waktu": datetime.now().isoformat(timespec="seconds"), "sesi": st.session_state.id_sesi,
        "model_llm": CFG.model_llm, "pertanyaan": pesan_pengguna, "jawaban": teks,
        "alat": (hasil or {}).get("alat", []),
        "sumber": [{"id": s["id"], "skor": round(s["skor"], 4)} for s in (hasil or {}).get("sumber", [])],
        "durasi": (hasil or {}).get("durasi"),
    })
    st.rerun()


def umpan_balik(pesan: dict) -> None:
    kunci = f"fb_{st.session_state.id_sesi}_{pesan['id']}"
    nilai = st.feedback("thumbs", key=kunci)
    sudah = st.session_state.setdefault("fb_tercatat", set())
    if nilai is not None and kunci not in sudah:
        sudah.add(kunci)
        catat("umpan_balik.jsonl", {"waktu": datetime.now().isoformat(timespec="seconds"),
                                     "sesi": st.session_state.id_sesi, "membantu": bool(nilai),
                                     "jawaban": pesan["teks"][:2000]})


def percakapan_baru() -> None:
    st.session_state.agen = Agen(muat_indeks())
    st.session_state.riwayat = []
    st.session_state.id_sesi = datetime.now().strftime("%Y%m%d%H%M%S%f")


def main() -> None:
    if not cek_akses():
        return
    try:
        indeks = muat_indeks()
    except (FileNotFoundError, RuntimeError) as e:
        st.error(f"Indeks regulasi belum siap.\n\n{e}")
        return
    if "agen" not in st.session_state:
        percakapan_baru()

    with st.sidebar:
        st.header("🎓 Asisten Layanan JAD")
        st.caption("Politeknik Negeri Lhokseumawe")
        if st.button("➕ Percakapan baru", use_container_width=True):
            percakapan_baru()
            st.rerun()
        st.session_state.detail = st.toggle("Tampilkan rujukan dan proses", value=True)
        st.divider()
        st.markdown(f"**Basis pengetahuan:** {indeks.info.get('jumlah_dokumen')} dokumen, "
                    f"{len(indeks.chunks)} potongan teks")
        st.markdown(f"**Model:** `{CFG.model_llm}`")
        st.divider()
        st.caption("Hasil pemeriksaan kelayakan bersifat indikatif. Penetapan resmi dilakukan melalui "
                   "penilaian angka kredit oleh tim penilai. Untuk kepastian, hubungi Subbagian Kepegawaian.")
        st.caption("Jangan memasukkan data pribadi yang tidak diperlukan (NIP, NIK, nomor rekening).")

    st.title("Asisten Layanan Kenaikan Jabatan Akademik")
    with st.chat_message("assistant"):
        st.markdown(SAPAAN)

    for pesan in st.session_state.riwayat:
        with st.chat_message(pesan["peran"]):
            st.markdown(pesan["teks"])
            if pesan["peran"] == "assistant":
                tampilkan_detail(pesan)
                if pesan.get("hasil"):
                    umpan_balik(pesan)

    pilihan = None
    if not st.session_state.riwayat:
        st.caption("Contoh pertanyaan:")
        kolom = st.columns(len(CONTOH))
        for k, contoh in zip(kolom, CONTOH):
            if k.button(contoh, use_container_width=True):
                pilihan = contoh

    masukan = st.chat_input("Tulis pertanyaan Anda...")
    if pilihan or masukan:
        proses(pilihan or masukan)


main()
