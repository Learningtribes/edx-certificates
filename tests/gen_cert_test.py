# -*- coding: utf-8 -*-
"""End-to-end certificate generation tests.

Ported from the Python 2 / nose original. What changed beyond syntax:

  * ``create_and_upload()`` in this fork requires positional ``username`` and
    ``employee_id`` and returns four values instead of three. The original test was never
    updated, so it raised ``TypeError`` before asserting anything - on Python 2 as well as
    on Python 3.
  * nose is replaced by pytest: ``assert_true`` / ``assert_false`` become plain asserts,
    ``SkipTest`` becomes ``pytest.skip``, ``mock`` becomes ``unittest.mock``, and the
    module-level ``setUp`` becomes module-level constants.
  * ``create_and_upload()`` names the PDF after the learner and course, so the artefact is
    discovered rather than assumed to be ``settings.CERT_FILENAME``.

The tests never reach S3 (``upload=False``), and they adapt to whether this machine can
sign: with a usable GnuPG keyring they assert the whole artefact set and verify the
detached signature, and without one they blank ``CERT_KEY_ID`` - the generator's own
off-switch - so PDF rendering is still exercised. See the ``signing`` fixture.
"""
from unittest import mock

import os
import shutil
import tempfile

import gnupg
import pypdf
import pytest

import gen_cert
import settings
from gen_cert import CertificateGenerationError, CertificateGen
from gen_cert import S3_CERT_PATH, S3_VERIFY_PATH
from tests.test_data import NAMES


# Placeholder values for the two arguments this fork made required. Neither reaches the
# rendered PDF of a default (no ``pdf_info``) certificate, so any stable value works.
TEST_USERNAME = 'test-user'
TEST_EMPLOYEE_ID = '000000'


def _course_ids():
    return sorted(settings.CERT_DATA.keys())


def _signing_ready():
    """Whether this machine can actually produce a signature.

    Asking python-gnupg itself is the only reliable check. ``shutil.which('gpg')``
    over-reports: the library rejects a ``gpg`` that is a symlink, which is one way
    Homebrew installs it, and it also needs the configured key in the keyring.
    """
    if not settings.CERT_KEY_ID:
        return True  # signing is switched off, so nothing is needed
    try:
        gpg = gnupg.GPG(gnupghome=settings.CERT_GPG_DIR)
        secret_keys = gpg.list_keys(True)
    except (OSError, RuntimeError, ValueError):
        # python-gnupg raises RuntimeError when no gpg binary can be used and
        # ValueError when CERT_GPG_DIR is not a keyring directory at all.
        return False
    return any(
        key.get('fingerprint', '').upper().endswith(settings.CERT_KEY_ID.upper())
        or key.get('keyid', '').upper() == settings.CERT_KEY_ID.upper()
        for key in secret_keys
    )


@pytest.fixture
def signing(monkeypatch):
    """Report whether signing is available, disabling it when it is not.

    Signing is not optional inside the generator, so without it every test here would
    error before rendering anything. Blanking the key id keeps the PDF half of the
    pipeline under test everywhere, and the signature half stays a real assertion
    wherever a usable GnuPG keyring exists - the certificate container, for instance.
    """
    ready = _signing_ready()
    if not ready:
        monkeypatch.setattr(gen_cert, 'CERT_KEY_ID', '')
    return ready


def _generate(cert, name, **kwargs):
    """Call create_and_upload() with this fork's signature."""
    return cert.create_and_upload(name, TEST_USERNAME, TEST_EMPLOYEE_ID, **kwargs)


def _single_file(directory, suffix):
    found = [entry for entry in os.listdir(directory) if entry.endswith(suffix)]
    assert len(found) == 1, 'expected exactly one {} in {}, found {}'.format(suffix, directory, found)
    return os.path.join(directory, found[0])


def test_cert_data_is_populated():
    """Guard the tests below: an empty CERT_DATA would make them vacuously pass."""
    assert _course_ids(), 'CERT_DATA has no courses; the generation tests would prove nothing'


def test_cert_gen(signing):
    """Generate one certificate per configured course and check every artefact."""
    for course_id in _course_ids():
        tmpdir = tempfile.mkdtemp()
        try:
            cert = CertificateGen(course_id, dir_prefix=tmpdir)
            download_uuid, verify_uuid, download_url, png_url = _generate(
                cert, 'John Smith',
                upload=False, cleanup=False,
            )

            assert download_uuid, 'no download uuid returned for {}'.format(course_id)
            assert png_url is None, 'png_url should only be set for example certificates'

            download_dir = os.path.join(tmpdir, S3_CERT_PATH, download_uuid)
            pdf = _single_file(download_dir, '.pdf')
            reader = pypdf.PdfReader(pdf)
            assert len(reader.pages) == 1, '{} produced {} pages'.format(course_id, len(reader.pages))
            text = ''.join(page.extract_text() or '' for page in reader.pages)
            assert 'John Smith' in text, 'learner name missing from {}'.format(pdf)

            if not signing:
                continue

            assert verify_uuid, 'no verify uuid returned for {}'.format(course_id)
            verify_dir = os.path.join(tmpdir, S3_VERIFY_PATH, verify_uuid)
            sig = _single_file(verify_dir, '.sig')
            assert os.path.getsize(sig) > 0, 'empty signature at {}'.format(sig)
            assert {os.path.basename(sig), 'valid.html', 'verify.html'} <= set(os.listdir(verify_dir))

            # verify_file(signature, signed_data): the signature comes first. Passing
            # them the other way round makes gpg look for a signature inside the PDF
            # and report 'signature expected but not found'.
            gpg = gnupg.GPG(gnupghome=settings.CERT_GPG_DIR)
            with open(sig, 'rb') as sig_handle:
                verified = gpg.verify_file(sig_handle, pdf)
            assert verified is not None, 'signature could not be read'
            assert verified.valid, 'signature did not verify: {}'.format(verified.status)
            assert (verified.fingerprint or '').upper().endswith(settings.CERT_KEY_ID.upper()), \
                'signed by {}, not {}'.format(verified.fingerprint, settings.CERT_KEY_ID)
        finally:
            if os.path.exists(tmpdir):
                shutil.rmtree(tmpdir)


@mock.patch('gen_cert.TMP_GEN_DIR', new_callable=tempfile.mkdtemp)
def test_creates_default_dir(gen_dir):
    """The generator creates its working directory if it is missing."""
    gen = None
    try:
        assert os.path.exists(gen_dir)
        shutil.rmtree(gen_dir)
        assert not os.path.exists(gen_dir)

        gen = CertificateGen(_course_ids()[0])
        assert os.path.exists(gen.dir_prefix)
    finally:
        if os.path.exists(gen_dir):
            shutil.rmtree(gen_dir)
        if gen is not None:
            # Guard against a faulty fixture wiping a real directory.
            assert gen.dir_prefix.startswith(gen_dir)
            shutil.rmtree(gen.dir_prefix, ignore_errors=True)


def test_cert_names(signing):
    """Render every name in NAMES without saving or uploading.

    This is the encoding test: the names cover Latin diacritics, CJK, Greek, Vietnamese,
    Arabic and Hebrew, and the renderer has to survive all of them.
    """
    course_id = _course_ids()[0]
    for name in NAMES:
        cert = CertificateGen(course_id)
        download_uuid, verify_uuid, download_url, png_url = _generate(cert, name, upload=False)
        assert download_uuid, 'no download uuid for name {!r}'.format(name)


def test_empty_signature_is_rejected(monkeypatch, tmp_path):
    """A GnuPG run that produces no output must fail, not ship an empty .sig.

    GnuPG can report failure through status only: no exception, no output. The old code
    wrote whatever came back, so a zero-byte ``.sig`` landed next to a ``valid.html`` and
    every verification link was quietly broken.
    """
    class _EmptySignature:
        data = b''
        status = 'no data'

    class _SilentGPG:
        def __init__(self, *args, **kwargs):
            pass

        def sign(self, **kwargs):
            return _EmptySignature()

    monkeypatch.setattr(gen_cert.gnupg, 'GPG', _SilentGPG)
    monkeypatch.setattr(gen_cert, 'CERT_KEY_ID', 'DEADBEEF')

    pdf_path = tmp_path / 'certificate.pdf'
    pdf_path.write_bytes(b'%PDF-1.4\n')

    cert = CertificateGen(_course_ids()[0])
    with pytest.raises(CertificateGenerationError):
        cert._generate_verification_page(
            name='John Smith',
            filename=str(pdf_path),
            output_dir=str(tmp_path / 'out'),
            verify_uuid='verify-uuid',
            download_url='https://example.com/certificate.pdf',
        )


def test_cert_upload():
    """Here -> S3 -> HTTP round trip. Requires a reachable S3 endpoint."""
    if not settings.CERT_AWS_ID or not settings.CERT_AWS_KEY:
        pytest.skip('CERT_AWS_ID / CERT_AWS_KEY not configured; no S3 round trip to test')

    import urllib.request

    cert = CertificateGen(_course_ids()[0])
    download_uuid, verify_uuid, download_url, png_url = _generate(cert, 'John Smith')
    assert download_url, 'upload returned no URL'

    # CERT_DOWNLOAD_URL is the URL a browser uses, so a devstack points it at the host port. Inside
    # the container that host is unreachable — the endpoint is reached as `localstack:4566` — so a
    # local-endpoint deployment is fetched from the service named in CERT_AWS_ENDPOINT.
    fetch_url = download_url
    endpoint = getattr(settings, 'CERT_AWS_ENDPOINT', None)
    if endpoint:
        from urllib.parse import urlsplit
        download_parts = urlsplit(download_url)
        endpoint_parts = urlsplit(endpoint)
        fetch_url = download_url.replace(
            '{0}://{1}'.format(download_parts.scheme, download_parts.netloc),
            '{0}://{1}'.format(endpoint_parts.scheme, endpoint_parts.netloc),
        )

    with urllib.request.urlopen(fetch_url) as response:
        body = response.read()
    assert body.startswith(b'%PDF'), 'downloaded object is not a PDF'


def test_wrong_signing_key_is_rejected(monkeypatch, tmp_path):
    """A signature made by a key other than CERT_KEY_ID must fail.

    GnuPG does not treat an unsatisfiable ``--default-key`` as an error: it signs with
    the agent's default secret key instead and returns a valid signature. Comparing the
    requested key id with the result is the only way to notice.
    """
    class _WrongKeySignature:
        data = b'-----BEGIN PGP SIGNATURE-----\n'
        status = 'signature created'
        fingerprint = 'AAAABBBBCCCCDDDDEEEEFFFF0000111122223333'

    class _WrongKeyGPG:
        def __init__(self, *args, **kwargs):
            pass

        def sign(self, **kwargs):
            return _WrongKeySignature()

    monkeypatch.setattr(gen_cert.gnupg, 'GPG', _WrongKeyGPG)
    monkeypatch.setattr(gen_cert, 'CERT_KEY_ID', 'DEADBEEF')

    pdf_path = tmp_path / 'certificate.pdf'
    pdf_path.write_bytes(b'%PDF-1.4\n')

    cert = CertificateGen(_course_ids()[0])
    with pytest.raises(CertificateGenerationError) as excinfo:
        cert._generate_verification_page(
            name='John Smith',
            filename=str(pdf_path),
            output_dir=str(tmp_path / 'out'),
            verify_uuid='verify-uuid',
            download_url='https://example.com/certificate.pdf',
        )
    assert 'not the configured' in str(excinfo.value)
