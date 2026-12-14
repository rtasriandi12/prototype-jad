"""Pengaturan prototipe.

Semua nilai dibaca dari file .env di folder utama proyek (lihat .env.example).
Folder-folder kerja juga didefinisikan di sini.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
DATASET_DEFAULT = ROOT / "data" / "dataset.xlsx"
INDEX_DIR = ROOT / "index"
HASIL_DIR = ROOT / "hasil"

# Supaya karakter khusus tidak membuat program berhenti saat dicetak di terminal Windows.
for _aliran in (sys.stdout, sys.stderr):
    try:
        _aliran.reconfigure(errors="replace")
    except Exception:
        pass


def _muat_env() -> None:
    file_env = ROOT / ".env"
    try:
        from dotenv import load_dotenv

        load_dotenv(file_env)
        return
    except ImportError:
        pass
    # Cadangan sederhana bila python-dotenv belum terpasang.
    if file_env.exists():
        for baris in file_env.read_text(encoding="utf-8-sig").splitlines():
            baris = baris.strip()
            if not baris or baris.startswith("#") or "=" not in baris:
                continue
            kunci, nilai = baris.split("=", 1)
            os.environ.setdefault(kunci.strip(), nilai.strip().strip('"').strip("'"))


_muat_env()


def _teks(nama: str, bawaan: str) -> str:
    nilai = os.getenv(nama, "").strip()
    return nilai if nilai else bawaan


def _angka(nama: str, bawaan, tipe=int):
    nilai = os.getenv(nama, "").strip()
    if not nilai:
        return bawaan
    try:
        return tipe(nilai)
    except ValueError:
        print(f"[peringatan] Nilai {nama}={nilai!r} di .env tidak valid, memakai {bawaan}.")
        return bawaan


def _boolean(nama: str, bawaan: bool) -> bool:
    nilai = os.getenv(nama, "").strip().lower()
    if not nilai:
        return bawaan
    return nilai in ("1", "true", "ya", "yes", "y")


@dataclass(frozen=True)
class Config:
    api_key: str
    model_llm: str
    model_embedding: str
    embed_dim: int
    thinking_level: str
    top_k: int
    chunk_size: int
    chunk_overlap: int
    sertakan_dicabut: bool
    batch_embed: int
    jeda_uji: float


CFG = Config(
    api_key=os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip(),
    model_llm=_teks("MODEL_LLM", "gemini-3.8-flash"),
    model_embedding=_teks("MODEL_EMBEDDING", "gemini-embedding-2"),
    embed_dim=_angka("EMBED_DIM", 768),
    thinking_level=os.getenv("THINKING_LEVEL", "").strip(),
    top_k=_angka("TOP_K", 5),
    chunk_size=_angka("CHUNK_SIZE", 1500),
    chunk_overlap=_angka("CHUNK_OVERLAP", 200),
    sertakan_dicabut=_boolean("SERTAKAN_DICABUT", False),
    batch_embed=_angka("BATCH_EMBED", 20),
    jeda_uji=_angka("JEDA_UJI", 5.0, float),
)


def ringkasan() -> str:
    """Ringkasan pengaturan (API key disamarkan) untuk dicetak/dicatat."""
    kunci = CFG.api_key
    samaran = (kunci[:4] + "..." + kunci[-4:]) if len(kunci) > 10 else ("(belum diisi)" if not kunci else "***")
    return (
        f"API key        : {samaran}\n"
        f"Model LLM      : {CFG.model_llm}\n"
        f"Thinking level : {CFG.thinking_level or '(bawaan model)'}\n"
        f"Model embedding: {CFG.model_embedding} ({CFG.embed_dim} dimensi)\n"
        f"Top-k          : {CFG.top_k}\n"
        f"Chunk          : {CFG.chunk_size} karakter, overlap {CFG.chunk_overlap}"
    )
