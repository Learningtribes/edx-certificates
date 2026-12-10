"""Example certificates and their PNG preview.

Example certificates are the one branch that produces a thumbnail: ``png_url`` is set
only when ``is_example_certificate`` is true and the PDF converts. Everything else
returns ``png_url = None``, which is what the platform relies on to decide whether to
show a preview in Studio.

This branch has already been wrong once (D38): the generator's cache was keyed on the
course and template but not on the example flag, so a preview queued after a learner
certificate produced no thumbnail at all, and the reverse order produced one for a
learner certificate. These tests pin both directions in a single process, which is the
only way that class of defect shows up.

No S3 involved: ``upload=False`` with ``copy_to_webroot`` into a temp directory, so the
PNG is produced and inspected locally.
"""
import os
import tempfile

import pypdf
import pytest
from PIL import Image

import gen_cert
import settings
from gen_cert import CertificateGen
from gen_cert import S3_CERT_PATH

from tests.gen_cert_test import TEST_EMPLOYEE_ID, TEST_USERNAME, _generate, signing  # noqa: F401


COURSE_ID = 'edx/Open_DemoX/edx_demo_course'
EXPECTED_DPI = 100


def _cert(is_example):
    return CertificateGen(
        COURSE_ID,
        settings.CERT_TEMPLATE_DIR + '/certificate-template.pdf',
        aws_id=None,
        aws_key=None,
        long_course='Demo Course',
        pdf_info=None,
        is_example_certificate=is_example,
    )


def _render(cert, root):
    """Render into ``root`` and return (uuid, pdf_path, png_path_or_None).

    `upload=False` renders without publishing, and `dir_prefix` keeps the artefacts where the
    caller can read them. This used to lean on `copy_to_webroot=True`, which no longer exists:
    the local web-root destination was removed once S3 became the only sink.
    """
    cert.dir_prefix = root
    download_uuid, verify_uuid, download_url, png_url = _generate(
        cert, 'John Smith',
        upload=False,
        # cleanup=False: with no local destination to copy into, the rendered artefacts stay in
        # dir_prefix, and deleting that directory before the caller reads it leaves nothing.
        cleanup=False,
    )
    published = os.path.join(root, S3_CERT_PATH, download_uuid)
    pdfs = [f for f in os.listdir(published) if f.endswith('.pdf')]
    assert len(pdfs) == 1, 'expected exactly one PDF, found {}'.format(pdfs)
    pdf_path = os.path.join(published, pdfs[0])
    png_path = os.path.splitext(pdf_path)[0] + '.png'
    return download_uuid, pdf_path, (png_path if png_url else None), png_url


def test_example_certificate_produces_a_png(signing):  # noqa: F811
    """The example branch must return a png_url and write the file beside the PDF."""
    root = tempfile.mkdtemp()
    _uuid, _pdf, png_path, png_url = _render(_cert(is_example=True), root)

    assert png_url is not None, 'example certificate returned no png_url'
    assert png_url.endswith('.png'), 'png_url should be the pdf url with .png: {}'.format(png_url)
    assert png_path and os.path.exists(png_path), 'png_url was set but no file was written'


def test_png_is_a_real_image_at_the_configured_dpi(signing):  # noqa: F811
    """The thumbnail must be a readable RGB image rendered at 100 dpi, not a stub."""
    root = tempfile.mkdtemp()
    _uuid, _pdf, png_path, _png_url = _render(_cert(is_example=True), root)

    with Image.open(png_path) as img:
        assert img.format == 'PNG'
        assert img.mode == 'RGB', 'alpha=False was requested; mode should be RGB'
        width, height = img.size
        dpi = img.info.get('dpi', (None, None))[0]

    # A letter page is 8.5in wide; at 100 dpi that is ~850 px. Allow a wide band so
    # the assertion pins "roughly the right size" rather than a template-specific value.
    assert 700 <= width <= 2000, 'unexpected PNG width {}, expected letter-ish at {} dpi'.format(width, EXPECTED_DPI)
    assert 500 <= height <= 3000, 'unexpected PNG height {}'.format(height)
    assert dpi and abs(dpi - EXPECTED_DPI) < 1, 'dpi metadata was {}, expected {}'.format(dpi, EXPECTED_DPI)


def test_learner_certificate_produces_no_png(signing):  # noqa: F811
    """The learner path must not emit a thumbnail, and must report png_url as None."""
    root = tempfile.mkdtemp()
    _uuid, pdf_path, _png_path, png_url = _render(_cert(is_example=False), root)

    assert png_url is None, 'a learner certificate reported a png_url'

    siblings = os.listdir(os.path.dirname(pdf_path))
    assert not [f for f in siblings if f.endswith('.png')], \
        'a learner certificate wrote a PNG: {}'.format(siblings)


def test_example_then_learner_in_one_process(signing):  # noqa: F811
    """Order matters: the thumbnail decision must not be latched across generations.

    This is the D38 shape. One CertificateGen object per kind, reusing the same
    process, example first.
    """
    root = tempfile.mkdtemp()
    _u1, _pdf1, _png1, example_url = _render(_cert(is_example=True), root)
    assert example_url is not None

    _u2, pdf2, _png2, learner_url = _render(_cert(is_example=False), root)
    assert learner_url is None, 'the learner certificate inherited the example flag'
    assert not [f for f in os.listdir(os.path.dirname(pdf2)) if f.endswith('.png')]


def test_learner_then_example_in_one_process(signing):  # noqa: F811
    """The reverse order must also work: the example still gets its thumbnail."""
    root = tempfile.mkdtemp()
    _u1, pdf1, _png1, learner_url = _render(_cert(is_example=False), root)
    assert learner_url is None
    assert not [f for f in os.listdir(os.path.dirname(pdf1)) if f.endswith('.png')]

    _u2, _pdf2, png2, example_url = _render(_cert(is_example=True), root)
    assert example_url is not None, 'the example certificate lost its thumbnail'
    assert png2 and os.path.exists(png2)


def test_png_conversion_failure_reports_none(monkeypatch, signing):  # noqa: F811
    """If the PDF cannot be rasterised, png_url must be None rather than a broken URL.

    The conversion is wrapped in a bare ``except``, so without this the caller would
    receive a URL pointing at a file that was never written.
    """
    monkeypatch.setattr(gen_cert.CertificateGen, '_render_pdf_to_image_fitz',
                        lambda self, *a, **k: False)

    root = tempfile.mkdtemp()
    _uuid, _pdf, _png, png_url = _render(_cert(is_example=True), root)
    assert png_url is None, 'a failed conversion still produced a png_url'


def test_png_is_a_single_page_render_of_the_pdf(signing):  # noqa: F811
    """The thumbnail must come from the certificate PDF, not another artefact."""
    root = tempfile.mkdtemp()
    _uuid, pdf_path, png_path, _png_url = _render(_cert(is_example=True), root)

    with open(pdf_path, 'rb') as fh:
        assert fh.read(4) == b'%PDF', 'the artefact is not a PDF'
    assert len(pypdf.PdfReader(pdf_path).pages) == 1

    with Image.open(png_path) as img:
        assert img.size[0] > 0 and img.size[1] > 0
