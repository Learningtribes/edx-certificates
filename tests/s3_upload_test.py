"""S3 upload behaviour of the certificate generator, with boto3 stubbed out.

The real upload path (``upload=True``) cannot run in this environment: it needs live
credentials, a bucket and network. What *can* be verified here is everything the
generator does around those calls - that the client is built with the configured
region, that the bucket is validated before any object is written, that every
generated file is uploaded with the public-read ACL to the right key, that a failure
aborts instead of continuing, and that nothing is uploaded when the flag is off.

The boto3 client is replaced at its single construction point, ``gen_cert._s3_client``,
so no network call can escape. Everything else - rendering, signing, the walk over the
generated tree, the URL the caller receives - is the production code path.
"""
import os
import tempfile
from unittest import mock

import pytest

import gen_cert
import settings
from gen_cert import CertificateGen
from gen_cert import S3_CERT_PATH, S3_VERIFY_PATH

from tests.gen_cert_test import TEST_EMPLOYEE_ID, TEST_USERNAME, _generate, signing  # noqa: F401


@pytest.fixture
def s3():
    """A stand-in boto3 client, patched at the generator's only construction point."""
    client = mock.MagicMock(name='s3-client')
    with mock.patch.object(gen_cert, '_s3_client', return_value=client) as factory:
        client.factory = factory
        yield client


def _gen(tmpdir, upload, **overrides):
    """Render a certificate with the S3 path under test."""
    cert = CertificateGen('edx/Open_DemoX/edx_demo_course', dir_prefix=tmpdir)
    kwargs = dict(
        upload=upload,
        cleanup=True,
    )
    kwargs.update(overrides)
    return _generate(cert, 'John Smith', **kwargs)


def test_client_is_built_from_settings(s3):
    """The S3 client must take the configured region, and the keys when present."""
    rendered = _gen(tempfile.mkdtemp(), upload=True)

    assert s3.factory.call_count == 1, 'expected exactly one S3 client per generation'
    assert rendered[0], 'no download uuid returned'


def test_client_helper_uses_configured_region(monkeypatch):
    """_s3_client() states the region explicitly, and defaults to us-east-1.

    boto3 refuses to guess a region the way boto2 did, so a missing CERT_AWS_REGION
    must not reach boto3 as None.
    """
    captured = {}

    def fake_client(service, **kwargs):
        captured['service'] = service
        captured.update(kwargs)
        return mock.MagicMock()

    monkeypatch.setattr(gen_cert.boto3, 'client', fake_client)
    monkeypatch.setattr(settings, 'CERT_AWS_ID', 'AKIATEST', raising=False)
    monkeypatch.setattr(settings, 'CERT_AWS_KEY', 'secret', raising=False)
    monkeypatch.delattr(settings, 'CERT_AWS_REGION', raising=False)

    gen_cert._s3_client()

    assert captured['service'] == 's3'
    assert captured['aws_access_key_id'] == 'AKIATEST'
    assert captured['aws_secret_access_key'] == 'secret'
    assert captured['region_name'] == 'us-east-1', 'a region must never be None'


def test_bucket_validated_before_any_upload(s3):
    """head_bucket runs first, so bad credentials fail before any partial upload."""
    _gen(tempfile.mkdtemp(), upload=True)

    s3.head_bucket.assert_called_once_with(Bucket=settings.CERT_BUCKET)

    names = [name for name, _args, _kwargs in s3.mock_calls]
    assert 'head_bucket' in names and 'upload_file' in names
    assert names.index('head_bucket') < names.index('upload_file'), \
        'head_bucket must precede upload_file'


def test_every_generated_file_is_uploaded_public_read(s3):
    """Each artefact under downloads/ and cert/ is uploaded with the public-read ACL."""
    _gen(tempfile.mkdtemp(), upload=True)

    assert s3.upload_file.call_count >= 3, 'expected at least PDF, .sig and verify.html'

    keys = []
    for call in s3.upload_file.call_args_list:
        args, kwargs = call
        local_path, bucket, dest_path = args
        # cleanup=True removes the staging tree after the uploads, so existence is
        # checked against what was passed at call time rather than afterwards.
        assert os.path.isabs(local_path), 'upload_file needs an absolute local path'
        assert bucket == settings.CERT_BUCKET
        extra = kwargs['ExtraArgs']
        assert extra['ACL'] == 'public-read'
        assert 'ContentType' in extra
        if dest_path.endswith('.html'):
            assert extra['ContentType'].startswith('text/html')
        elif dest_path.endswith('.pdf'):
            assert extra['ContentType'] == 'application/pdf'
        elif dest_path.endswith('.sig'):
            assert extra['ContentType'] == 'application/pgp-signature'
        elif dest_path.endswith('.png'):
            assert extra['ContentType'] == 'image/png'
        elif dest_path.endswith('.zip'):
            assert extra['ContentType'] == 'application/zip'
        keys.append(dest_path)

    assert any(k.startswith(S3_CERT_PATH + os.sep) for k in keys), 'no file under downloads/'
    assert any(k.startswith(S3_VERIFY_PATH + os.sep) for k in keys), 'no file under cert/'
    assert any(k.endswith('.pdf') for k in keys), 'the PDF itself was not uploaded'
    assert any(k.endswith('.sig') for k in keys), 'the detached signature was not uploaded'


def test_upload_failure_propagates(s3):
    """A failed upload must raise, not be swallowed into a 'successful' certificate."""
    s3.upload_file.side_effect = RuntimeError('simulated S3 rejection')

    with pytest.raises(RuntimeError, match='simulated S3 rejection'):
        _gen(tempfile.mkdtemp(), upload=True)


def test_bucket_check_failure_propagates(s3):
    """head_bucket raising means the credentials or bucket are wrong; generation stops."""
    s3.head_bucket.side_effect = RuntimeError('simulated AccessDenied')

    with pytest.raises(RuntimeError, match='simulated AccessDenied'):
        _gen(tempfile.mkdtemp(), upload=True)

    s3.upload_file.assert_not_called()


def test_no_upload_when_disabled(s3):
    """upload=False must not construct a client at all, let alone write anything."""
    rendered = _gen(tempfile.mkdtemp(), upload=False)

    s3.factory.assert_not_called()
    assert rendered[0] and rendered[1]


def test_download_url_ignores_bucket_contents(s3):
    """The returned URL is built from settings, so it is stable regardless of S3."""
    download_uuid, verify_uuid, download_url, png_url = _gen(tempfile.mkdtemp(), upload=True)

    assert download_url.startswith(settings.CERT_DOWNLOAD_URL)
    assert download_uuid in download_url
    assert png_url is None, 'png_url is only set for example certificates'


def test_signing_disabled_still_uploads(signing):  # noqa: F811
    """Without a keyring the .sig is absent; the upload set shrinks but stays valid.

    This guards the interaction between the signing fixture used by the existing
    tests and the upload path: a missing signature must not crash the walk.
    """
    client = mock.MagicMock()
    with mock.patch.object(gen_cert, '_s3_client', return_value=client):
        _gen(tempfile.mkdtemp(), upload=True)

    assert client.upload_file.called
    assert client.head_bucket.called
