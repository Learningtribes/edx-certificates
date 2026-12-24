"""`CertificateExport` after S3 became the only destination.

The class used to switch on `S3_UPLOAD` and `COPY_TO_WEB_ROOT`. Both are gone: S3 is the only
sink, and which S3-compatible service it is comes from `CERT_AWS_ENDPOINT`. So the cases worth
testing are no longer "which combination of flags" but three things that can still go wrong:

  * the constituents are read from the bucket, and a missing one is skipped rather than fatal
  * the zip is uploaded back to the bucket
  * the S3 client is built from settings, so a local endpoint is honoured

There is no local-fallback case to test any more — that path was removed, and testing its absence
would only assert an AttributeError.
"""
import zipfile
from unittest import mock

import pytest

import gen_cert
import settings


@pytest.fixture
def restore_settings():
    """Put the S3 settings back, whatever a test did to them.

    `gen_cert.BUCKET` is read at import time from settings, so a test that changes it leaves the
    module pointing at the wrong bucket for every test that follows.
    """
    saved_settings = {
        name: getattr(settings, name, None)
        for name in ('CERT_AWS_ENDPOINT', 'CERT_AWS_ID', 'CERT_AWS_KEY',
                     'CERT_AWS_REGION', 'CERT_BUCKET')
    }
    saved_bucket = gen_cert.BUCKET
    yield
    for name, value in saved_settings.items():
        setattr(settings, name, value)
    gen_cert.BUCKET = saved_bucket


class _StubS3:
    """Records calls and answers a fixed set of objects."""

    def __init__(self, present):
        self.present = set(present)
        self.uploaded = []
        self.headed = []

    def head_bucket(self, **kwargs):
        return {}

    def head_object(self, Bucket, Key):
        self.headed.append(Key)
        if Key not in self.present:
            from botocore.exceptions import ClientError
            raise ClientError(
                {'Error': {'Code': '404'}, 'ResponseMetadata': {'HTTPStatusCode': 404}}, 'HeadObject')
        return {'ContentLength': 10}

    def download_file(self, Bucket, Key, Filename):
        with open(Filename, 'wb') as handle:
            handle.write(b'%PDF-1.4 probe')

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None):
        self.uploaded.append((Key, ExtraArgs))

    def close(self):
        pass


def _run_export(stub, paths):
    """Run one export against the stub. Returns the upload list, the url, and any error."""
    with mock.patch.object(gen_cert, '_s3_client', return_value=stub):
        with gen_cert.CertificateExport("course-v1:Export+probe+1", paths) as export:
            url = export.create_and_upload()
            zip_name = export.zip_file_name
            entries = zipfile.ZipFile(zip_name).namelist()
    return stub.uploaded, url, entries, None


def test_constituents_are_read_from_the_bucket(restore_settings):
    """The one path that matters: a PDF present in the bucket ends up in the zip."""
    stub = _StubS3({'downloads/u1/one_Certificate.pdf'})
    uploaded, url, entries, error = _run_export(stub, ['u1/one_Certificate.pdf'])

    assert error is None
    assert stub.headed == ['downloads/u1/one_Certificate.pdf'], stub.headed
    assert entries == ['one_Certificate.pdf'], entries
    assert url.startswith(settings.CERT_DOWNLOAD_URL)


def test_the_zip_is_uploaded_to_the_bucket(restore_settings):
    stub = _StubS3({'downloads/u1/one_Certificate.pdf'})
    uploaded, _url, _entries, error = _run_export(stub, ['u1/one_Certificate.pdf'])

    assert error is None
    assert len(uploaded) == 1, uploaded
    key, extra = uploaded[0]
    assert key.startswith('downloads/certs-zip/'), key
    assert key.endswith('.zip'), key
    assert extra == {'ACL': 'public-read', 'ContentType': 'application/zip'}, extra


def test_missing_constituent_is_skipped_not_fatal(restore_settings):
    """One absent PDF must not stop the rest of the export."""
    stub = _StubS3({'downloads/u1/one_Certificate.pdf'})
    uploaded, _url, entries, error = _run_export(
        stub, ['u1/one_Certificate.pdf', 'u2/gone_Certificate.pdf'])

    assert error is None, error
    assert entries == ['one_Certificate.pdf'], entries
    assert len(uploaded) == 1


def test_client_is_built_without_a_local_endpoint_in_production(restore_settings):
    """CERT_AWS_ENDPOINT defaults to None, which is boto3's "real AWS" value."""
    settings.CERT_AWS_ENDPOINT = None
    with mock.patch.object(gen_cert.boto3, 'client') as client:
        gen_cert._s3_client()
    assert client.call_args.kwargs['endpoint_url'] is None


def test_client_honours_a_local_endpoint(restore_settings):
    settings.CERT_AWS_ENDPOINT = 'http://localstack:4566'
    with mock.patch.object(gen_cert.boto3, 'client') as client:
        gen_cert._s3_client()
    assert client.call_args.kwargs['endpoint_url'] == 'http://localstack:4566'
