"""Fixtures for the certificate generation tests.

``CERT_TEMPLATE_DIR`` defaults to a path inside the platform checkout, because that
is where the production deployment keeps the course-wide fallback template. Here the
same role is played by the v1 template that ships in ``template_data/``, exposed under
the filename the generator expects.
"""
import os
import shutil
import tempfile

import pytest

import settings


BUNDLED_V1_TEMPLATE = os.path.join(
    settings.TEMPLATE_DIR, 'v1-cert-templates', 'certificate-template-edX-DemoX.pdf',
)


@pytest.fixture(scope='session')
def _cert_template_dir():
    template_dir = tempfile.mkdtemp(prefix='cert-templates-')
    try:
        shutil.copyfile(
            BUNDLED_V1_TEMPLATE, os.path.join(template_dir, 'certificate-template.pdf'),
        )
        yield template_dir
    finally:
        shutil.rmtree(template_dir, ignore_errors=True)


@pytest.fixture(autouse=True)
def cert_template_dir(monkeypatch, _cert_template_dir):
    """Point the generator at the bundled template for every test in this package."""
    monkeypatch.setattr(settings, 'CERT_TEMPLATE_DIR', _cert_template_dir)
    return _cert_template_dir
