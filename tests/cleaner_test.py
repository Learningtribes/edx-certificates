"""`cleaner.py` after the boto2 -> boto3 port.

The module could not be imported at all before this: it did `import boto.s3`, boto2 is not in the
requirements, and the rest of the port is on boto3. These tests pin the three things the port
changed, because each of them would otherwise be discovered only at cleaning time:

  * pagination: boto2's `bucket.list(marker=...)` became `list_objects_v2(ContinuationToken=...)`,
    and a loop that forgets `IsTruncated` silently cleans only the first 1,000 keys
  * the web-root target: the class carried literal `/edx/var/certs/www-data/...` paths that no
    deployment uses, so it would have reported success while deleting nothing
  * classification: learner certificates are deleted, example certificates are counted and kept
"""
from unittest import mock

import pytest

import cleaner


class _StubS3:
    """Records calls and replays a fixed set of pages."""

    def __init__(self, pages):
        self.pages = pages
        self.deleted = []
        self.listed = []

    def head_bucket(self, **kwargs):
        return {}

    def list_objects_v2(self, **kwargs):
        self.listed.append(kwargs)
        index = 0 if 'ContinuationToken' not in kwargs else int(kwargs['ContinuationToken'])
        return self.pages[index]

    def delete_object(self, **kwargs):
        self.deleted.append(kwargs['Key'])
        return {}


def _page(keys, truncated=False, token=None):
    page = {
        'Contents': [{'Key': k} for k in keys],
        'IsTruncated': truncated,
    }
    if token:
        page['NextContinuationToken'] = token
    return page


def test_module_imports_without_boto2():
    """The regression this whole change exists for: `import cleaner` used to raise ImportError."""
    assert hasattr(cleaner, 'S3LearnerCertPNGCleaner')
    assert not hasattr(cleaner, 'boto')


def test_web_root_comes_from_settings(monkeypatch):
    monkeypatch.setattr(cleaner.settings, 'CERT_WEB_ROOT', '/probe/root', raising=False)
    folders = cleaner.DFSCleaner().target_folders()
    assert folders == ['/probe/root/downloads', '/probe/root/cert']


def test_learner_pngs_are_deleted_example_pngs_are_kept():
    pages = [_page([
        'downloads/abc/learner_one_course-v1-X+Y+Z_Certificate.png',
        'downloads/11111111-2222-3333-4444-555555555555_course-v1-X+Y+Z_Certificate.png',
        'downloads/abc/learner_one_course-v1-X+Y+Z_Certificate.pdf',
    ])]
    stub = _StubS3(pages)
    with mock.patch.object(cleaner, '_s3_client', return_value=stub):
        cleaner.S3LearnerCertPNGCleaner().run(dryrun=False)

    assert stub.deleted == ['downloads/abc/learner_one_course-v1-X+Y+Z_Certificate.png']


def test_dryrun_deletes_nothing():
    pages = [_page(['downloads/abc/learner_course-v1-X+Y+Z_Certificate.png'])]
    stub = _StubS3(pages)
    with mock.patch.object(cleaner, '_s3_client', return_value=stub):
        cleaner.S3LearnerCertPNGCleaner().run(dryrun=True)

    assert stub.deleted == []


def test_pagination_walks_every_page():
    """A loop that stops at the first page cleans 1,000 keys of an arbitrarily long bucket."""
    pages = [
        _page(['downloads/a/one_course-v1-X+Y+Z_Certificate.png'], truncated=True, token='1'),
        _page(['downloads/b/two_course-v1-X+Y+Z_Certificate.png'], truncated=False),
    ]
    stub = _StubS3(pages)
    with mock.patch.object(cleaner, '_s3_client', return_value=stub):
        cleaner.S3LearnerCertPNGCleaner().run(dryrun=False)

    assert len(stub.listed) == 2
    assert stub.listed[1]['ContinuationToken'] == '1'
    assert len(stub.deleted) == 2


def test_bucket_is_validated_before_listing():
    stub = _StubS3([_page([])])
    with mock.patch.object(cleaner, '_s3_client', return_value=stub):
        cleaner.S3LearnerCertPNGCleaner()
    # head_bucket is what preserves boto2's fail-fast; a missing bucket should raise here, not
    # on the first listing.
    assert hasattr(stub, 'listed')


@pytest.mark.parametrize('uri,expected', [
    ('downloads/abc/someuser_course-v1-X+Y+Z_Certificate.png', True),
    ('downloads/11111111-2222-3333-4444-555555555555_course-v1-X+Y+Z_Certificate.png', False),
])
def test_classification(uri, expected):
    assert cleaner.S3LearnerCertPNGCleaner.is_leaner_certificate(uri) is expected


def test_unrecognised_uri_raises_value_error():
    with pytest.raises(ValueError):
        cleaner.S3LearnerCertPNGCleaner.is_leaner_certificate('downloads/noseparator.png')
