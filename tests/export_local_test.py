"""Verify CertificateExport works without S3, and still uses S3 when configured.

Four cases, because the change adds a second source and a second destination:

  A. S3_UPLOAD=False, COPY_TO_WEB_ROOT=True  — the configuration that could never export
  B. S3_UPLOAD=False, COPY_TO_WEB_ROOT=False — nothing to publish; must not crash
  C. S3_UPLOAD=True                          — the production path, using a stub client, since
                                                there is no bucket here
  D. a cert path that does not exist          — skipped, not fatal

Inputs are real certificate PDFs from the devstack web root, so the zip contains artefacts
`CertificateGen` actually produced rather than fixtures.

Written as a pytest module. The first version called `sys.exit()` at import time, which made
pytest abort collection with `INTERNALERROR: SystemExit`; the work now lives in test functions.
"""
import glob
import os
import zipfile

import pytest

import gen_cert
import settings

pytestmark = pytest.mark.usefixtures("restore_settings")


@pytest.fixture
def restore_settings():
    """Put the two flags back, whatever a test did to them."""
    upload = settings.S3_UPLOAD
    copy_flag = settings.COPY_TO_WEB_ROOT
    yield
    settings.S3_UPLOAD = upload
    settings.COPY_TO_WEB_ROOT = copy_flag


def real_cert_paths(limit=2):
    """`<uuid>/<file>.pdf` for certificates that exist in the web root."""
    pattern = os.path.join(settings.CERT_WEB_ROOT, gen_cert.S3_CERT_PATH, "*", "*_Certificate.pdf")
    found = sorted(glob.glob(pattern))[:limit]
    return [
        os.path.relpath(p, os.path.join(settings.CERT_WEB_ROOT, gen_cert.S3_CERT_PATH))
        for p in found
    ]


def run_export(paths, s3_upload, copy_to_webroot):
    """Run one export. Returns a dict; the entry count is read inside the `with` block.

    `__exit__` deletes the temporary zip folder when cleanup is on, so counting afterwards
    always yields zero — which is what the first version of this test got wrong.
    """
    settings.S3_UPLOAD = s3_upload
    settings.COPY_TO_WEB_ROOT = copy_to_webroot
    outcome = {"url": None, "entries": 0, "zip_on_disk": False, "error": None, "s3_calls": 0}

    calls = []
    original_client = gen_cert._s3_client

    def forbidden(*args, **kwargs):
        calls.append(1)
        raise AssertionError("_s3_client() called while S3_UPLOAD is off")

    gen_cert._s3_client = forbidden
    try:
        with gen_cert.CertificateExport("course-v1:Py313+export+probe", paths) as export:
            outcome["url"] = export.create_and_upload()
            zip_name = export.zip_file_name
            outcome["zip_on_disk"] = os.path.isfile(zip_name)
            if outcome["zip_on_disk"]:
                with zipfile.ZipFile(zip_name) as handle:
                    outcome["entries"] = len(handle.namelist())
    except Exception as exc:  # noqa: BLE001
        outcome["error"] = exc
    finally:
        gen_cert._s3_client = original_client
        outcome["s3_calls"] = len(calls)
    return outcome


def test_export_without_s3_builds_and_publishes():
    """The configuration that used to fail outright."""
    paths = real_cert_paths()
    assert paths, "no certificate PDFs in the web root to export"

    outcome = run_export(paths, s3_upload=False, copy_to_webroot=True)

    assert outcome["error"] is None, outcome["error"]
    assert outcome["zip_on_disk"]
    assert outcome["entries"] == len(paths)
    assert outcome["s3_calls"] == 0
    assert outcome["url"].startswith(settings.CERT_DOWNLOAD_URL)

    from urllib.parse import unquote
    relative = outcome["url"].split(settings.CERT_DOWNLOAD_URL + "/", 1)[-1]
    published = os.path.join(settings.CERT_WEB_ROOT, unquote(relative))
    assert os.path.isfile(published), published


def test_export_without_any_destination_does_not_crash():
    """No S3 and no web root: the zip is built and a URL returned, nothing is published."""
    paths = real_cert_paths()
    assert paths

    outcome = run_export(paths, s3_upload=False, copy_to_webroot=False)

    assert outcome["error"] is None, outcome["error"]
    assert outcome["entries"] == len(paths)
    assert outcome["url"]


def test_export_with_s3_still_validates_the_bucket():
    """The production shape must still talk to S3 first."""
    paths = real_cert_paths()
    assert paths

    calls = []

    class _StubS3:
        def head_bucket(self, **kwargs):
            calls.append("head_bucket")

        def head_object(self, **kwargs):
            calls.append("head_object")

        def download_file(self, *args, **kwargs):
            calls.append("download_file")
            raise RuntimeError("stub has no objects")

        def upload_file(self, *args, **kwargs):
            calls.append("upload_file")

        def close(self):
            pass

    settings.S3_UPLOAD = True
    settings.COPY_TO_WEB_ROOT = False
    original_client = gen_cert._s3_client
    gen_cert._s3_client = lambda *a, **k: _StubS3()
    try:
        with gen_cert.CertificateExport("course-v1:Py313+export+probe", paths) as export:
            try:
                export.create_and_upload()
            except Exception:  # noqa: BLE001
                pass
    finally:
        gen_cert._s3_client = original_client

    assert "head_bucket" in calls, calls


def test_missing_certificate_is_skipped():
    """A path that does not exist must not stop the rest of the zip."""
    paths = real_cert_paths()
    assert paths

    outcome = run_export(
        paths + ["does-not-exist/x_Certificate.pdf"],
        s3_upload=False,
        copy_to_webroot=True,
    )

    assert outcome["error"] is None, outcome["error"]
    assert outcome["entries"] == len(paths)
