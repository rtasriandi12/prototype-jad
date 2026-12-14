"""Tahap 1: memastikan API key, model LLM, dan model embedding bisa dipakai.

Pemakaian: python src/cek_koneksi.py
"""
from __future__ import annotations

import sys

import llm
from config import ringkasan


def main() -> int:
    print("Pengaturan yang dipakai:")
    print(ringkasan())

    print("\n1) Menguji model LLM...")
    try:
        balasan = llm.generate("Anda menjawab sesingkat mungkin.", "Balas hanya dengan satu kata: SIAP")
    except llm.GeminiError as e:
        print(f"   GAGAL\n{e}")
        return 1
    print(f"   OK, balasan model: {balasan!r}")

    print("\n2) Menguji model embedding...")
    try:
        dokumen = llm.embed_dokumen([
            ("Uji", "Syarat kenaikan jabatan akademik dari Lektor ke Lektor Kepala."),
            ("Uji", "Resep membuat kue bolu pandan yang lembut."),
        ])
        query = llm.embed_query("persyaratan naik jabatan ke lektor kepala")
    except llm.GeminiError as e:
        print(f"   GAGAL\n{e}")
        return 1
    skor = dokumen @ query
    print(f"   OK, dimensi vektor: {dokumen.shape[1]}")
    print(f"   Kemiripan dengan teks jabatan akademik: {skor[0]:.3f}")
    print(f"   Kemiripan dengan teks resep kue      : {skor[1]:.3f}")
    if skor[0] <= skor[1]:
        print("   Catatan: hasil di atas janggal (teks yang relevan seharusnya lebih mirip).")

    print("\nKoneksi siap. Langkah berikutnya: letakkan dokumen di data/raw lalu jalankan")
    print("  python src/ingest.py ekstrak")
    return 0


if __name__ == "__main__":
    sys.exit(main())
