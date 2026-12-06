# SPDX-License-Identifier: AGPL-3.0-or-later
"""Extractor and manifest, proven without a network or a fixture file.

The PDF test builds a one-page PDF in memory with PyMuPDF and round-trips it, so
the real extractor runs in CI with no checked-in binary. HTML and clean_text are
pure. The manifest tests pin the origin invariant (exactly one of path/url),
because that ambiguity is how a document silently ingests from the wrong place.
"""

import inspect
from pathlib import Path

import pytest
from aerset_worker.corpus.manifest import CorpusEntry, load_manifest
from aerset_worker.extract import clean_text, extract_html, extract_pdf, extract_text, slice_of


def test_clean_text_mends_hyphenated_linewrap_and_collapses():
    raw = "El opera-\ndor de la aero-\nnave    debe\n\n\n\ntener seguro."
    out = clean_text(raw)
    assert "operador" in out
    assert "aeronave" in out
    assert "  " not in out  # runs of spaces collapsed
    assert "\n\n\n" not in out  # excess blank lines collapsed
    assert "\n\n" in out  # paragraph break preserved


def test_extract_html_drops_chrome_and_keeps_content():
    html = """
    <html><head><style>.x{color:red}</style><title>t</title></head>
    <body>
      <nav>Inicio Contacto Menú</nav>
      <script>window.track()</script>
      <article>
        <h1>Espacios protegidos</h1>
        <p>El vuelo requiere autorización del gestor.</p>
      </article>
      <footer>Aviso legal</footer>
    </body></html>
    """
    out = extract_html(html)
    assert "autorización del gestor" in out
    assert "Espacios protegidos" in out
    # Chrome subtrees are gone.
    assert "track" not in out
    assert "Contacto" not in out
    assert "Aviso legal" not in out


def test_extract_pdf_round_trip():
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "El seguro RC es obligatorio para uso comercial.")
    data = doc.tobytes()
    doc.close()

    out = extract_pdf(data)
    assert "seguro RC es obligatorio" in out


def test_extract_text_dispatches_by_extension():
    # Plain text passes through, cleaned.
    assert extract_text(b"hola  mundo", filename="notas.txt") == "hola mundo"
    # HTML routed to the HTML extractor.
    out = extract_text(b"<p>uno</p><p>dos</p>", content_type="text/html")
    assert "uno" in out and "dos" in out


class TestAnEntryCanBeONLYAFEWPAGES:
    """`pages` (issue #36): a compilation goes in piece by piece.

    The bug this chases is not a loud one. A wrong range extracts, chunks and
    embeds just the same: the pass comes out green and what is left is a corpus
    that answers a specific-category question with the LUC chapter.
    """

    def _book(self, page_count: int = 6):
        pymupdf = pytest.importorskip("pymupdf")
        doc = pymupdf.open()
        for n in range(page_count):
            doc.new_page().insert_text((72, 72), f"Capitulo {n + 1} de la recopilacion.")
        data = doc.tobytes()
        doc.close()
        return data

    def _entry(self, pages, **kw):
        return CorpusEntry(source="EASA", title="x", path="easa/libro.pdf", pages=pages, **kw)

    def test_only_what_was_asked_for_is_extracted(self):
        data = self._book()
        entry = self._entry("2-3, 5")
        out = extract_text(data, filename="libro.pdf", pages=slice_of(entry, data))
        for expected in ("Capitulo 2", "Capitulo 3", "Capitulo 5"):
            assert expected in out
        for absent in ("Capitulo 1", "Capitulo 4", "Capitulo 6"):
            assert absent not in out

    def test_with_no_pages_it_extracts_whole_and_without_opening_the_pdf(self):
        """The 21 whole-file documents do not pay for a parse they do not use."""
        assert slice_of(CorpusEntry(source="AESA", title="x", path="a.pdf"), b"") is None

    def test_the_ranges_are_1_based_and_inclusive(self):
        assert self._entry("2-3, 5").page_indices(6) == [1, 2, 4]
        assert self._entry("4").page_indices(6) == [3]

    def test_a_range_beyond_the_document_is_an_ERROR_and_not_a_trim(self):
        """It means the store holds ANOTHER edition, not that pages are spare."""
        with pytest.raises(ValueError, match="not the edition"):
            self._entry("2-9").page_indices(6)

    @pytest.mark.parametrize("spec", ["3-1", "0-2", "hola", "2-3, 3-4", "5-6, 1-2"])
    def test_the_impossible_and_the_overlapping_are_rejected_at_load(self, spec):
        """An overlap pays twice for the same text and duplicates it in the search."""
        with pytest.raises(ValueError):
            self._entry(spec)

    def test_pages_over_a_url_is_rejected(self):
        with pytest.raises(ValueError, match="fetched url"):
            CorpusEntry(source="EASA", title="x", url="https://e/x.pdf", pages="1-2")

    def test_several_entries_of_the_SAME_file_do_not_clash_on_the_key(self):
        """`(source, url)` is UNIQUE in `corpus_documents`: without the fragment,
        three guides from the same PDF would fight over a single row."""
        urls = {self._entry(s).origin_url for s in ("37-203", "297-331", "447-510")}
        assert len(urls) == 3
        assert self._entry("37-203").origin_url == "file://easa/libro.pdf#page=37-203"

    def test_the_identity_does_NOT_depend_on_how_the_range_is_written(self):
        """Reflowing a space cannot mint a second row that nothing sweeps."""
        assert self._entry("2-3, 5").origin_url == self._entry("2-3,5").origin_url

    def test_an_entry_with_no_pages_keeps_its_usual_url(self):
        """Adding the field cannot re-ingest the 21 documents that were already
        there."""
        assert CorpusEntry(source="AESA", title="x", path="a.pdf").origin_url == "file://a.pdf"


def test_the_ingest_and_the_health_review_BOTH_pass_the_slice():
    """If only one passes it, `corpus_health` says `stale` for ever (issue #36).

    Both are the same comparison —the review is the ingest without the writes—
    so a slice that honours one and not the other denounces daily a document that
    is perfectly up to date. An alarm nobody can turn off is the alarm everybody
    learns to ignore, which is exactly what `corpus/review.py` exists to end.
    """
    from aerset_worker import ingest_corpus
    from aerset_worker.corpus import review

    for module, func_name in ((ingest_corpus, "ingest_entry"), (review, "_review_entry")):
        code = inspect.getsource(getattr(module, func_name))
        assert "slice_of(entry" in code, f"{func_name} does not compute the page crop of its input"
        assert "pages=" in code, f"{func_name} does not hand the crop to the extractor"


def test_manifest_entry_requires_exactly_one_origin():
    with pytest.raises(ValueError, match="exactly one"):
        CorpusEntry(source="AESA", title="x")  # neither path nor url
    with pytest.raises(ValueError, match="exactly one"):
        CorpusEntry(source="AESA", title="x", path="a.pdf", url="https://e/a")  # both

    local = CorpusEntry(source="AESA", title="x", path="aesa/a.pdf")
    assert local.origin_url == "file://aesa/a.pdf"
    web = CorpusEntry(source="MITECO", title="y", url="https://e/y.pdf")
    assert web.origin_url == "https://e/y.pdf"


def test_seed_manifest_parses_and_enabled_entries_are_fetchable():
    manifest = Path(__file__).resolve().parents[1] / "corpus" / "manifest.toml"
    entries = load_manifest(manifest)
    assert entries, "seed manifest should declare the AESA/MITECO documents"
    # Every enabled entry must resolve to a real origin, not a placeholder.
    for e in entries:
        if e.enabled:
            assert e.url or e.path, f"enabled entry {e.title!r} declares no origin"
    # The official AESA open-category pages are wired and on.
    aesa_urls = [e for e in entries if e.source == "AESA" and e.url and e.enabled]
    assert aesa_urls, "the AESA open-category pages should be enabled"
    # MITECO's licence obligation is declared where its data appears.
    miteco = [e for e in entries if e.source == "MITECO"]
    assert miteco and all(e.license and e.attribution for e in miteco)

    # An enabled `path` entry must point at a file that is actually there, or the
    # ingest fails on it. Corpus PDFs are deliberately not committed, so on a
    # clean checkout they are absent: skip rather than fail, and never silently
    # pass — the same contract as the RLS tests and the local database.
    files_dir = manifest.parent / "files"
    missing = [
        e.path for e in entries if e.enabled and e.path and not (files_dir / e.path).exists()
    ]
    if missing:
        pytest.skip(f"corpus files not collected here: {', '.join(missing)}")
    for e in entries:
        if e.enabled and e.path:
            assert (files_dir / e.path).stat().st_size > 0, f"{e.path} is empty"
