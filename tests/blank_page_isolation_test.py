"""The blank certificate base must not be shared between certificates.

`BLANK_PDFS` used to cache a `PdfReader` opened once at import, and every generator did
`copy.copy(BLANK_PDFS[...]).pages[0]` before merging the learner's overlay onto it.

That is only safe while nothing has read `.pages` on the cached reader. `PdfReader`
flattens the page tree into a per-instance `flattened_pages` list on first access, and
`copy.copy()` copies `__dict__`, so once the cached reader has been flattened every
shallow copy hands back the same `PageObject` and each `merge_page()` accumulates on it.
The agent reuses one `CertificateGen` per course, so in a long-running process the
second learner's certificate would carry the first learner's text.

The current design caches the blank PDFs as bytes and builds a reader per certificate,
which has no such state. These tests pin that property rather than the symptom, because
the symptom only appears once something pokes the shared reader.
"""
import io

import pypdf
import pytest
from reportlab.pdfgen import canvas

import gen_cert


BLANK_KINDS = ('landscape-A4', 'landscape-letter')


def _overlay(text, y=400):
    """A one-page PDF carrying `text`, standing in for a rendered learner overlay."""
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=(842, 595))
    page.drawString(60, y, text)
    page.save()
    return buffer.getvalue()


def _render(page, overlay_page):
    """Merge `overlay_page` onto `page` and return the text a reader would see."""
    page.merge_page(overlay_page)
    writer = pypdf.PdfWriter()
    writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return pypdf.PdfReader(out).pages[0].extract_text().strip()


@pytest.mark.parametrize('kind', BLANK_KINDS)
def test_cached_blank_pdfs_are_bytes_not_readers(kind):
    """Caching a reader is what made the sharing possible; keep the cache inert."""
    cached = gen_cert.BLANK_PDFS[kind]
    assert isinstance(cached, bytes), (
        'BLANK_PDFS[{}] is a {}, not bytes. A cached PdfReader is shared by every '
        'copy.copy() of it once it has been flattened.'.format(kind, type(cached).__name__)
    )
    assert cached.startswith(b'%PDF')


@pytest.mark.parametrize('kind', BLANK_KINDS)
def test_blank_page_returns_an_independent_page_each_call(kind):
    """Two certificates must never share one PageObject."""
    first = gen_cert.blank_page(kind)
    second = gen_cert.blank_page(kind)

    assert first is not second, (
        'blank_page() returned the same PageObject twice; merging onto one certificate '
        'would write onto the other'
    )


@pytest.mark.parametrize('kind', BLANK_KINDS)
def test_one_certificate_never_carries_another_learners_text(kind):
    """Generate two certificates in sequence and check the first name does not bleed."""
    alice = _render(
        gen_cert.blank_page(kind),
        pypdf.PdfReader(io.BytesIO(_overlay('ALICE-OVERLAY', 500))).pages[0],
    )
    bob = _render(
        gen_cert.blank_page(kind),
        pypdf.PdfReader(io.BytesIO(_overlay('BOB-OVERLAY', 450))).pages[0],
    )

    assert 'ALICE-OVERLAY' in alice
    assert 'BOB-OVERLAY' in bob
    assert 'ALICE-OVERLAY' not in bob, (
        "the second certificate carries the first learner's overlay: {}"
        .format(bob)
    )


def test_cached_blank_bytes_survive_repeated_use():
    """Reading the cached bytes must not consume or mutate them."""
    kind = 'landscape-A4'
    before = gen_cert.BLANK_PDFS[kind]
    for _ in range(3):
        gen_cert.blank_page(kind)
    assert gen_cert.BLANK_PDFS[kind] == before


@pytest.mark.parametrize('kind', BLANK_KINDS)
def test_inspecting_the_cache_cannot_arm_page_sharing(kind):
    """The regression that matters: reading the cache first must not share pages.

    With a cached `PdfReader`, `reader.pages` flattens the page tree, and every later
    `copy.copy(reader).pages[0]` returns that same flattened `PageObject`. That is the
    exact sequence that leaked one learner's overlay onto the next. Nothing in the
    current code reads the cache directly, so no end-to-end test reproduces it - the
    arming step has to be simulated here.

    With the bytes cache there is no reader to flatten, so this holds by construction.
    """
    cached = gen_cert.BLANK_PDFS[kind]

    if not isinstance(cached, bytes):
        # Old shape: simulate the arming step the production path could add at any time.
        list(cached.pages)

    first = gen_cert.blank_page(kind)
    second = gen_cert.blank_page(kind)
    assert first is not second, (
        'reading the cache made blank_page() hand out one shared PageObject; every '
        'certificate generated after this point would accumulate overlays'
    )
