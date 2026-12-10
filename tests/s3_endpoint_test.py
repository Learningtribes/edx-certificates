"""`_s3_client()` honours CERT_AWS_ENDPOINT and the checksum setting.

Two properties matter and neither was covered:

  * `CERT_AWS_ENDPOINT` must reach boto3 as `endpoint_url`, and its default of None must stay
    None so boto3 keeps using the real AWS endpoint. A development stack overrides it; production
    does not, and this asserts the production case explicitly rather than by omission.
  * `request_checksum_calculation` must be 'when_required'. boto3 1.34+ adds a CRC32 checksum by
    default and LocalStack 3.8 rejects it on UploadPart with "Checksum Type mismatch"; real S3
    accepts it either way.
"""
from unittest import mock

import gen_cert
import settings


def test_endpoint_is_passed_through(monkeypatch):
    monkeypatch.setattr(settings, "CERT_AWS_ENDPOINT", "http://localstack:4566", raising=False)
    with mock.patch.object(gen_cert.boto3, "client") as client:
        gen_cert._s3_client()
    assert client.call_args.kwargs["endpoint_url"] == "http://localstack:4566"


def test_endpoint_defaults_to_none(monkeypatch):
    """Production behaviour: no endpoint_url means boto3 uses the real AWS endpoint."""
    monkeypatch.setattr(settings, "CERT_AWS_ENDPOINT", None, raising=False)
    with mock.patch.object(gen_cert.boto3, "client") as client:
        gen_cert._s3_client()
    assert client.call_args.kwargs["endpoint_url"] is None


def test_checksum_calculation_is_when_required():
    with mock.patch.object(gen_cert.boto3, "client") as client:
        gen_cert._s3_client()
    config = client.call_args.kwargs["config"]
    assert config.request_checksum_calculation == "when_required"


def test_region_still_defaults_to_us_east_1(monkeypatch):
    """Unchanged behaviour: region is explicit so boto3 does not have to guess."""
    monkeypatch.setattr(settings, "CERT_AWS_REGION", None, raising=False)
    with mock.patch.object(gen_cert.boto3, "client") as client:
        gen_cert._s3_client()
    assert client.call_args.kwargs["region_name"] == "us-east-1"
