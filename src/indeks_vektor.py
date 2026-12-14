"""Penyimpanan vektor sederhana berbasis NumPy (pencarian eksak dengan cosine similarity).

Isi folder index/:
  chunks.jsonl  satu baris JSON per chunk (teks + metadata)
  vektor.npy    matriks embedding (jumlah_chunk x dimensi), sudah dinormalkan
  info.json     model embedding, dimensi, waktu pembuatan, parameter chunking

Untuk ratusan hingga beberapa ribu chunk, pencarian eksak ini cepat dan hasilnya
tidak terpengaruh perkiraan (approximate) seperti pada sebagian vector database.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime

import numpy as np

import llm
from chunking import Chunk
from config import CFG, INDEX_DIR

FILE_CHUNK = INDEX_DIR / "chunks.jsonl"
FILE_VEKTOR = INDEX_DIR / "vektor.npy"
FILE_INFO = INDEX_DIR / "info.json"


def _sidik(c: Chunk) -> str:
    """Sidik jari isi chunk; chunk yang tidak berubah tidak perlu di-embedding ulang."""
    bahan = f"{CFG.model_embedding}|{CFG.embed_dim}|{llm.format_dokumen(c.judul_lengkap(), c.teks)}"
    return hashlib.sha1(bahan.encode("utf-8")).hexdigest()


def _cache_lama() -> dict[str, np.ndarray]:
    if not (FILE_CHUNK.exists() and FILE_VEKTOR.exists()):
        return {}
    try:
        vektor = np.load(FILE_VEKTOR)
        with open(FILE_CHUNK, encoding="utf-8") as f:
            sidik = [json.loads(b).get("sidik") for b in f if b.strip()]
        if len(sidik) != len(vektor):
            return {}
        return {s: vektor[i] for i, s in enumerate(sidik) if s}
    except Exception:
        return {}


def bangun(chunks: list[Chunk]) -> dict:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    cache = _cache_lama()
    sidik = [_sidik(c) for c in chunks]
    perlu = [i for i, s in enumerate(sidik) if s not in cache]
    print(f"Chunk total: {len(chunks)} | dipakai ulang dari indeks lama: {len(chunks) - len(perlu)} "
          f"| perlu embedding baru: {len(perlu)}")

    baru: dict[str, np.ndarray] = {}
    if perlu:
        matriks = llm.embed_dokumen([(chunks[i].judul_lengkap(), chunks[i].teks) for i in perlu])
        baru = {sidik[i]: matriks[n] for n, i in enumerate(perlu)}

    vektor = np.stack([baru.get(s, cache.get(s)) for s in sidik]).astype(np.float32)

    sementara = INDEX_DIR / "vektor.tmp.npy"
    np.save(sementara, vektor)
    os.replace(sementara, FILE_VEKTOR)
    with open(FILE_CHUNK, "w", encoding="utf-8") as f:
        for c, s in zip(chunks, sidik):
            f.write(json.dumps({**c.ke_dict(), "sidik": s}, ensure_ascii=False) + "\n")
    info = {
        "model_embedding": CFG.model_embedding,
        "dimensi": int(vektor.shape[1]),
        "jumlah_chunk": len(chunks),
        "jumlah_dokumen": len({c.doc_id for c in chunks}),
        "chunk_size": CFG.chunk_size,
        "chunk_overlap": CFG.chunk_overlap,
        "dibuat": datetime.now().isoformat(timespec="seconds"),
    }
    FILE_INFO.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**info, "embedding_baru": len(perlu)}


class IndeksVektor:
    def __init__(self):
        if not (FILE_INFO.exists() and FILE_CHUNK.exists() and FILE_VEKTOR.exists()):
            raise FileNotFoundError("Indeks belum dibuat. Jalankan dulu: python src/ingest.py indeks")
        self.info = json.loads(FILE_INFO.read_text(encoding="utf-8"))
        if (self.info.get("model_embedding") != CFG.model_embedding
                or int(self.info.get("dimensi", 0)) != CFG.embed_dim):
            raise RuntimeError(
                f"Indeks dibuat dengan {self.info.get('model_embedding')} ({self.info.get('dimensi')} dimensi), "
                f"sedangkan .env sekarang memakai {CFG.model_embedding} ({CFG.embed_dim} dimensi).\n"
                "Jalankan ulang: python src/ingest.py indeks"
            )
        with open(FILE_CHUNK, encoding="utf-8") as f:
            self.chunks = [json.loads(b) for b in f if b.strip()]
        self.vektor = np.load(FILE_VEKTOR)
        self._dicabut = np.array([c.get("status") == "dicabut" for c in self.chunks], dtype=bool)

    def cari(self, pertanyaan: str, top_k: int | None = None,
             sertakan_dicabut: bool | None = None) -> list[dict]:
        k = top_k or CFG.top_k
        sertakan = CFG.sertakan_dicabut if sertakan_dicabut is None else sertakan_dicabut
        q = llm.embed_query(pertanyaan)
        skor = self.vektor @ q
        if not sertakan:
            skor = np.where(self._dicabut, -np.inf, skor)
        urutan = np.argsort(-skor)[:k]
        return [{**self.chunks[i], "skor": float(skor[i])} for i in urutan if np.isfinite(skor[i])]
