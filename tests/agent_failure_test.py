"""Failure handling in the agent's main loop.

The failure path is the one production actually hits: when rendering raises, the agent
must post an ``error`` reply so the LMS can move the certificate from ``generating`` to
``error`` and the learner sees something actionable instead of "we're working on it".

The loop is infinite, so these tests drive a single iteration by feeding a scripted
manager whose ``get_length`` returns a job once and then raises ``StopIteration`` to
break out. ``main()`` and its reply shapes are exercised unmodified; only the XQueue
manager and the renderer are replaced.
"""
import json
import sys
from unittest import mock

import pytest

import certificate_agent
import settings


COURSE_ID = 'course-v1:edX+DemoX+Demo_Course'


class ScriptedManager:
    """A stand-in XQueue manager that yields one submission and then stops the loop."""

    def __init__(self, submission):
        self.submission = submission
        self.replies = []
        self._pulled = False

    def get_length(self):
        if self._pulled:
            raise StopIteration('script finished')
        return 1

    def get_submission(self):
        self._pulled = True
        return self.submission

    def respond(self, reply):
        self.replies.append(reply)


def _submission(body):
    return {
        'xqueue_header': json.dumps({
            'lms_callback_url': 'http://lms/update_certificate?key=k',
            'lms_key': 'k',
            'queue_name': 'certificates',
        }),
        'xqueue_body': json.dumps(body),
    }


def _run_one_iteration(monkeypatch, submission, cert_factory):
    """Run main() until the scripted manager raises StopIteration.

    ``cert_factory`` provides the object returned by ``CertificateGen(...)``, so the
    constructor succeeds and the failure can be injected exactly where production
    hits it: inside ``create_and_upload``.
    """
    manager = ScriptedManager(submission)
    monkeypatch.setattr(certificate_agent, 'XQueuePullManager', lambda *a, **k: manager)
    monkeypatch.setattr(certificate_agent, 'CertificateGen', lambda *a, **k: cert_factory())
    monkeypatch.setattr(settings, 'DEBUG', False)

    fake_args = mock.Mock(aws_id=None, aws_key=None)
    monkeypatch.setattr(certificate_agent, 'parse_args', lambda *a, **k: fake_args)

    with mock.patch.object(certificate_agent, 'args', fake_args, create=True):
        with pytest.raises(StopIteration):
            certificate_agent.main()
    return manager


class FailingRender:
    """A CertificateGen stand-in whose create_and_upload raises."""

    def __init__(self, exc):
        self.exc = exc

    def create_and_upload(self, *a, **k):
        raise self.exc


BASE_BODY = {
    'action': 'create',
    'course_id': COURSE_ID,
    'username': 'learner',
    'employee_id': '1',
    'course_name': 'Demo Course',
    'name': 'Demo Learner',
}


def test_render_failure_posts_an_error_reply(monkeypatch):
    """A raising renderer must produce an ``error`` reply, not silence."""
    manager = _run_one_iteration(
        monkeypatch, _submission(BASE_BODY),
        lambda: FailingRender(RuntimeError('simulated render failure')),
    )

    assert len(manager.replies) == 1, 'exactly one reply expected on failure'
    reply = manager.replies[0]
    body = json.loads(reply['xqueue_body'])

    assert 'error' in body, 'the LMS keys off the presence of "error"'
    assert 'simulated render failure' in body['error']
    assert body['username'] == 'learner'
    assert body['course_id'] == COURSE_ID
    assert 'error_reason' in body, 'the LMS stores error_reason on the certificate'


def test_error_reason_carries_type_location_and_subject(monkeypatch):
    """error_reason is what an operator reads, so it must identify the failure."""
    manager = _run_one_iteration(
        monkeypatch, _submission(BASE_BODY),
        lambda: FailingRender(ValueError('bad template')),
    )
    reason = json.loads(manager.replies[0]['xqueue_body'])['error_reason']

    assert 'learner' in reason and COURSE_ID in reason, 'must name the subject'
    assert 'ValueError' in reason, 'must name the exception type'
    assert 'bad template' in reason, 'must carry the message'
    assert ':' in reason, 'must carry a file:line locator'


def test_header_is_echoed_back_unchanged(monkeypatch):
    """The reply header must be the submission header, or the LMS cannot find the row."""
    submission = _submission(BASE_BODY)
    manager = _run_one_iteration(
        monkeypatch, submission, lambda: FailingRender(RuntimeError('x')),
    )

    assert manager.replies[0]['xqueue_header'] == submission['xqueue_header']


@pytest.mark.parametrize('exc', [
    IOError('certificate-template.pdf: no such file'),
    ValueError('unreadable template'),
])
def test_constructor_failure_posts_an_error_reply(monkeypatch, exc):
    """A template the renderer cannot open must be reported, not dropped.

    CertificateGen reads the per-request template in its constructor. When that raised, the
    agent logged and skipped the submission with no reply, so the certificate stayed in
    ``generating`` and XQueue kept re-serving the same request.
    """
    def unreadable_template():
        raise exc

    manager = _run_one_iteration(monkeypatch, _submission(BASE_BODY), unreadable_template)

    assert len(manager.replies) == 1, 'a constructor failure must still be answered'
    body = json.loads(manager.replies[0]['xqueue_body'])
    assert str(exc) in body['error']
    assert body['username'] == 'learner'
    assert body['course_id'] == COURSE_ID
    assert type(exc).__name__ in body['error_reason']


def test_unparseable_submission_is_skipped_silently(monkeypatch):
    """A malformed body must not crash the loop; there is nothing to reply to."""
    submission = {'xqueue_header': '{}', 'xqueue_body': json.dumps({'action': 'create'})}

    def never_called():
        raise AssertionError('the renderer must not run for an unparseable submission')

    manager = _run_one_iteration(monkeypatch, submission, never_called)
    assert manager.replies == [], 'no reply is possible without a course_id'


def test_export_failure_posts_an_error_reply(monkeypatch):
    """The export branch has its own handler; it must also report, not raise."""
    body = dict(BASE_BODY, action='export', certs_path='/tmp/certs')

    class BoomExport:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            raise RuntimeError('simulated export failure')

        def __exit__(self, *exc):
            return False

    manager = ScriptedManager(_submission(body))
    monkeypatch.setattr(certificate_agent, 'XQueuePullManager', lambda *a, **k: manager)
    monkeypatch.setattr(certificate_agent, 'CertificateExport', BoomExport)
    monkeypatch.setattr(settings, 'DEBUG', False)
    fake_args = mock.Mock(aws_id=None, aws_key=None)
    monkeypatch.setattr(certificate_agent, 'parse_args', lambda *a, **k: fake_args)

    with mock.patch.object(certificate_agent, 'args', fake_args, create=True):
        with pytest.raises(StopIteration):
            certificate_agent.main()

    assert len(manager.replies) == 1
    reply_body = json.loads(manager.replies[0]['xqueue_body'])
    assert 'error' in reply_body
    assert 'simulated export failure' in reply_body['error']
    assert reply_body['course_id'] == COURSE_ID
