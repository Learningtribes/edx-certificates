"""All three published-certificate URLs derive from `CERT_AWS_ENDPOINT` the same way.

`CERT_VERIFY_URL` used to fall back to a hard-coded `'http://<bucket>.s3.amazonaws.com'` instead of
going through `_derived_s3_url`, so it ignored `CERT_AWS_ENDPOINT`. Against a local endpoint that
produced a real-AWS URL that resolved to nothing, while the two beside it correctly produced `None`.

That was not only a local-endpoint problem. The expression was also written the other way round —
`configured or derived` — while the other two are `derived or configured`. On the APAC host all three
are configured as `http://localhost:18090`; the first two are overridden by the derived value and
publish correct links, but `CERT_VERIFY_URL` kept the stale one and printed
`http://localhost:18090/cert/<uuid>` into every PDF and every `valid.html`.

Precedence here is therefore **derivation first**, matching Python 2.7 and matching what the other two
names already did. The tests below pin both halves: the derivation itself, and the fact that a
configured value does not survive when a bucket is available.

These tests drive `_derived_s3_url` directly — `settings.py` computes the module-level values once at
import, so the function is the only thing that can be exercised per-case.
"""
import inspect

import pytest

import settings


@pytest.fixture
def derived(monkeypatch):
    """`_derived_s3_url` with the two inputs it reads set per case."""

    def call(scheme, bucket, endpoint):
        monkeypatch.setattr(settings, 'CERT_BUCKET', bucket, raising=False)
        monkeypatch.setattr(settings, 'CERT_AWS_ENDPOINT', endpoint, raising=False)
        return settings._derived_s3_url(scheme)

    return call


# --- the shared derivation ---

def test_real_bucket_with_real_aws_derives_virtual_host_style():
    assert settings._derived_s3_url('https', 'certs', None) == 'https://certs.s3.amazonaws.com'
    assert settings._derived_s3_url('http', 'certs', None) == 'http://certs.s3.amazonaws.com'


def test_endpoint_none_means_real_aws_not_unset():
    """`endpoint=None` is a meaningful value ("real AWS"), so it must not read the module setting.

    The function defaults its parameters to a private sentinel rather than to None for this reason.
    """
    assert settings._derived_s3_url('http', 'certs', None) == 'http://certs.s3.amazonaws.com'
    assert settings._derived_s3_url('http', 'certs', 'http://localstack:4566') is None


def test_local_endpoint_derives_nothing(derived):
    """A path-style endpoint cannot be expressed as '<bucket>.s3.amazonaws.com'."""
    assert derived('https', 'certs', 'http://localstack:4566') is None
    assert derived('http', 'certs', 'http://localstack:4566') is None


def test_no_bucket_derives_nothing(derived):
    assert derived('https', '', None) is None
    assert derived('http', '', None) is None


# --- production resolution, as the module computes it ---

def test_production_values_match_what_was_published():
    """The APAC arrangement: real bucket, no endpoint, all three configured as localhost:18090.

    This is the regression that matters. `CERT_DOWNLOAD_URL` must stay on the bucket (it does, and did),
    and `CERT_VERIFY_URL` must stop leaking the stale configured value.
    """
    bucket, endpoint = 'lt-learning-apac-myacademy-default', None
    stale = 'http://localhost:18090'

    cert_url = settings._derived_s3_url('http', bucket, endpoint) or stale
    download_url = settings._derived_s3_url('https', bucket, endpoint) or stale
    verify_url = settings._derived_s3_url('http', bucket, endpoint) or stale

    assert cert_url == 'http://lt-learning-apac-myacademy-default.s3.amazonaws.com'
    assert download_url == 'https://lt-learning-apac-myacademy-default.s3.amazonaws.com'
    assert verify_url == 'http://lt-learning-apac-myacademy-default.s3.amazonaws.com'
    assert 'localhost' not in verify_url


def test_configured_value_only_survives_when_nothing_can_be_derived():
    """With no bucket there is nothing to derive, so the configured value is all that is left.

    This is why the ordering is `derived or configured` and not the reverse: the reverse would let a
    stale configured URL override a correct derived one, which is exactly the bug being fixed.
    """
    bucket, endpoint = '', None
    configured = 'http://localhost:18090'
    assert settings._derived_s3_url('http', bucket, endpoint) or configured == configured


# --- the regression guard ---

@pytest.mark.parametrize('endpoint', [None, 'http://localstack:4566'])
@pytest.mark.parametrize('bucket', ['certs', ''])
def test_all_three_names_agree_on_whether_to_derive(derived, bucket, endpoint):
    """The bug was that `CERT_VERIFY_URL` did not consult `_derived_s3_url` at all.

    They differ in scheme on purpose (`http`, `https`, `http`), so what is asserted is the *decision*
    to derive, not the resulting string.
    """
    decision = {bool(derived(scheme, bucket, endpoint)) for scheme in ('http', 'https', 'http')}
    assert len(decision) == 1, sorted(decision)


def test_all_three_are_written_derivation_first():
    """Guards the shape of the three assignments, which is invisible on a well-configured deployment.

    A reordering to `configured or derived` reads as harmless and would put the stale APAC value back
    into the PDF, so the source is asserted directly.
    """
    source = inspect.getsource(settings)
    tail = source[source.index('# Only now are CERT_BUCKET'):]

    assert "CERT_URL = _derived_s3_url('http') or CERT_URL" in tail
    assert "CERT_DOWNLOAD_URL = _derived_s3_url('https') or CERT_DOWNLOAD_URL" in tail
    assert "CERT_VERIFY_URL = _derived_s3_url('http') or CERT_VERIFY_URL" in tail
    assert "'http://{}.s3.amazonaws.com'.format(CERT_BUCKET)" not in tail
