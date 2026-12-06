# SPDX-License-Identifier: AGPL-3.0-or-later
"""The regulatory corpus: a declared manifest of AESA/MITECO source documents.

The manifest (corpus/manifest.toml) is the seam where documents enter the
system. Each entry names a source document — a local PDF you dropped in
corpus/files/, or a public URL — and the metadata every citation needs: source,
doc_type, vintage and the licence/attribution that makes reusing it defensible.
ingest_corpus.py reads the manifest, extracts each document and feeds the proven
pipeline.
"""
