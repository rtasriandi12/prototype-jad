"""Pembungkus panggilan ke Gemini API: pembuatan jawaban (LLM) dan embedding.

Semua panggilan ke Google dikumpulkan di file ini supaya mudah diganti
(misalnya ke model lain) tanpa mengubah bagian program yang lain.
"""
from __future__ import annotations

import time

import numpy as np

from config import CFG


class GeminiError(RuntimeError):
    """Kesalahan saat memanggil Gemini API, dengan pesan yang mudah dipahami."""

    def __init__(self, pesan: str, kode: int | None = None):
        super().__init__(pesan)
        self.kode = kode


_klien = None
KODE_COBA_LAGI = {429, 500, 502, 503, 504}


def _ambil_klien():
    global _klien
    if _klien is None:
        try:
            from google import genai
        except ImportError as e:
            raise GeminiError(
                "Library google-genai belum terpasang. Jalankan: pip install -r requirements.txt"
            ) from e
        if not CFG.api_key:
            raise GeminiError(
                "GEMINI_API_KEY belum diisi. Salin file .env.example menjadi .env, lalu isi API key Anda."
            )
        from google.genai import types

        # Batas waktu tunggu 90 detik supaya program tidak macet tanpa kabar.
        _klien = genai.Client(api_key=CFG.api_key, http_options=types.HttpOptions(timeout=90_000))
    return _klien


def _types():
    try:
        from google.genai import types
    except ImportError as e:
        raise GeminiError(
            "Library google-genai belum terpasang. Jalankan: pip install -r requirements.txt"
        ) from e
    return types


def _kode_error(e: Exception) -> int | None:
    kode = getattr(e, "code", None)
    if isinstance(kode, int):
        return kode
    teks = str(e)
    for k in (429, 503, 500, 502, 504, 404, 403, 400):
        if str(k) in teks:
            return k
    if "RESOURCE_EXHAUSTED" in teks:
        return 429
    if "UNAVAILABLE" in teks:
        return 503
    return None


def _pesan_error(e: Exception, kode: int | None) -> str:
    dasar = f"Panggilan ke Gemini gagal ({'kode ' + str(kode) if kode else type(e).__name__}): {e}"
    teks = str(e).upper()
    if kode == 404:
        return dasar + (
            "\n-> Nama model tidak ditemukan. Periksa MODEL_LLM / MODEL_EMBEDDING di file .env."
            "\n   Daftar model terbaru: https://ai.google.dev/gemini-api/docs/models"
        )
    if "API_KEY" in teks or kode == 403:
        return dasar + "\n-> API key tidak valid atau tidak punya akses. Periksa GEMINI_API_KEY di file .env."
    if kode == 429:
        return dasar + (
            "\n-> Kuota/batas permintaan habis. Tunggu beberapa menit (atau sampai kuota harian pulih),"
            "\n   lalu coba lagi. Untuk mode uji, perbesar JEDA_UJI di .env atau pakai --batas."
        )
    if "TIMEOUT" in teks or "TIMED OUT" in teks or "Timeout" in type(e).__name__:
        return dasar + "\n-> Tidak ada jawaban dalam 90 detik. Coba lagi, atau ganti MODEL_LLM ke model yang lebih ringan."
    if kode == 400 and "THINKING" in teks:
        return dasar + "\n-> Nilai THINKING_LEVEL tidak didukung model ini. Kosongkan THINKING_LEVEL di .env."
    return dasar


def _dengan_coba_ulang(fungsi, maks_coba: int = 6):
    jeda = 5.0
    for coba in range(1, maks_coba + 1):
        try:
            return fungsi()
        except GeminiError:
            raise
        except Exception as e:  # kesalahan dari library google-genai / jaringan
            kode = _kode_error(e)
            if kode in KODE_COBA_LAGI and coba < maks_coba:
                print(f"  [info] Gemini sibuk atau batas permintaan tercapai (kode {kode}). "
                      f"Mencoba lagi dalam {jeda:.0f} detik... ({coba}/{maks_coba - 1})")
                time.sleep(jeda)
                jeda = min(jeda * 2, 60.0)
                continue
            raise GeminiError(_pesan_error(e, kode), kode) from e


# ---------------------------------------------------------------- embedding

def _embedding_generasi_2() -> bool:
    # gemini-embedding-2 tidak menerima task_type; jenis tugas ditulis di dalam teks.
    return CFG.model_embedding.startswith("gemini-embedding-2")


def format_dokumen(judul: str, teks: str) -> str:
    """Teks yang benar-benar dikirim ke model embedding untuk satu chunk dokumen."""
    if _embedding_generasi_2():
        judul = (judul or "none").replace("|", "/").replace("\n", " ")
        return f"title: {judul} | text: {teks}"
    return f"{judul}\n\n{teks}" if judul else teks


def format_query(pertanyaan: str) -> str:
    """Teks yang dikirim ke model embedding untuk pertanyaan pengguna."""
    if _embedding_generasi_2():
        return f"task: search result | query: {pertanyaan}"
    return pertanyaan


def _embed(daftar_teks: list[str], task_type: str) -> np.ndarray:
    types = _types()
    klien = _ambil_klien()
    vektor: list[list[float]] = []
    ukuran = max(1, CFG.batch_embed)
    total = len(daftar_teks)
    for awal in range(0, total, ukuran):
        kelompok = daftar_teks[awal:awal + ukuran]
        if _embedding_generasi_2():
            # Satu Content per teks agar setiap teks mendapat vektornya sendiri.
            isi = [types.Content(parts=[types.Part(text=t)]) for t in kelompok]
            konfigurasi = types.EmbedContentConfig(output_dimensionality=CFG.embed_dim)
        else:
            isi = kelompok
            konfigurasi = types.EmbedContentConfig(task_type=task_type, output_dimensionality=CFG.embed_dim)
        hasil = _dengan_coba_ulang(
            lambda: klien.models.embed_content(model=CFG.model_embedding, contents=isi, config=konfigurasi)
        )
        nilai = [e.values for e in (hasil.embeddings or [])]
        if len(nilai) != len(kelompok):
            raise GeminiError(
                f"Jumlah vektor dari model ({len(nilai)}) tidak sama dengan jumlah teks ({len(kelompok)})."
            )
        vektor.extend(nilai)
        if total > ukuran:
            print(f"  embedding {min(awal + ukuran, total)}/{total}")
    matriks = np.asarray(vektor, dtype=np.float32)
    norma = np.linalg.norm(matriks, axis=1, keepdims=True)
    norma[norma == 0] = 1.0
    return matriks / norma  # dinormalkan: hasil kali titik = cosine similarity


def embed_dokumen(item: list[tuple[str, str]]) -> np.ndarray:
    """item: daftar (judul, teks). Mengembalikan matriks (n, dimensi) yang sudah dinormalkan."""
    return _embed([format_dokumen(j, t) for j, t in item], "RETRIEVAL_DOCUMENT")


def embed_query(pertanyaan: str) -> np.ndarray:
    """Vektor (dimensi,) untuk satu pertanyaan, sudah dinormalkan."""
    return _embed([format_query(pertanyaan)], "RETRIEVAL_QUERY")[0]


# ---------------------------------------------------------------- LLM

def _ambil_teks(respons) -> str:
    try:
        bagian = respons.candidates[0].content.parts or []
        teks = "".join(p.text for p in bagian if getattr(p, "text", None) and not getattr(p, "thought", False))
        if teks:
            return teks
    except (AttributeError, IndexError, TypeError):
        pass
    return getattr(respons, "text", None) or ""


def generate(instruksi_sistem: str, prompt: str) -> str:
    """Meminta jawaban dari model LLM."""
    types = _types()
    klien = _ambil_klien()
    pengaturan = {"system_instruction": instruksi_sistem}
    if CFG.thinking_level:
        pengaturan["thinking_config"] = types.ThinkingConfig(thinking_level=CFG.thinking_level)
    # Catatan: temperature sengaja tidak dikirim. Model Gemini generasi baru mengabaikannya
    # dan dokumentasi Google menyatakan parameter itu akan ditolak pada model berikutnya.
    konfigurasi = types.GenerateContentConfig(**pengaturan)
    respons = _dengan_coba_ulang(
        lambda: klien.models.generate_content(model=CFG.model_llm, contents=prompt, config=konfigurasi)
    )
    teks = _ambil_teks(respons).strip()
    if not teks:
        alasan = ""
        try:
            alasan = str(respons.candidates[0].finish_reason)
        except (AttributeError, IndexError, TypeError):
            pass
        return f"(Model tidak mengembalikan teks{'; alasan: ' + alasan if alasan else ''})"
    return teks


def generate_dengan_alat(instruksi_sistem: str, riwayat: list, deklarasi_alat: list[dict]):
    """Satu langkah percakapan dengan function calling. Mengembalikan respons mentah Gemini."""
    types = _types()
    klien = _ambil_klien()
    pengaturan = {
        "system_instruction": instruksi_sistem,
        "tools": [types.Tool(function_declarations=deklarasi_alat)],
    }
    if CFG.thinking_level:
        pengaturan["thinking_config"] = types.ThinkingConfig(thinking_level=CFG.thinking_level)
    konfigurasi = types.GenerateContentConfig(**pengaturan)
    return _dengan_coba_ulang(
        lambda: klien.models.generate_content(model=CFG.model_llm, contents=riwayat, config=konfigurasi)
    )


def ambil_teks(respons) -> str:
    return _ambil_teks(respons).strip()
