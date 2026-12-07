# -*- coding: utf-8 -*-

"""
Settings file for the certificate agent
"""

import json
import os
import yaml

from logsettings import get_logger_config


# pathlib, not the third-party `path` package: that package renamed `path` to `Path` in
# version 7 and the old name is gone. pathlib is stdlib and covers every use here.
from pathlib import Path


ROOT_PATH = Path(__file__).resolve().parent
REPO_PATH = ROOT_PATH
ENV_ROOT = REPO_PATH.parent

# Override CERT_PRIVATE_DIR if you have have private templates, fonts, etc.
CERT_PRIVATE_DIR = REPO_PATH

# If CERT_PRIVATE_DIR is set in the environment use it
if 'CERT_PRIVATE_DIR' in os.environ:
    CERT_PRIVATE_DIR = Path(os.environ['CERT_PRIVATE_DIR'])

# This directory and file must exist in CERT_PRIVATE_DIR
# if you are using custom templates and custom cert config
TEMPLATE_DATA_SUBDIR = 'template_data'
CERT_DATA_FILE = 'cert-data.yml'

# DEFAULTS
DEBUG = False

# This needs to be set on MacOS or anywhere you want logging to simply go
# to an output file.
LOGGING_DEV_ENV = True
LOGGING = get_logger_config(ENV_ROOT,
                            logging_env="dev",
                            local_loglevel="INFO",
                            dev_env=LOGGING_DEV_ENV,
                            debug=False)

# Default for the gpg dir
# Specify the CERT_KEY_ID before running the test suite
CERT_GPG_DIR = '{0}/.gnupg'.format(os.environ['HOME'])
# dummy key:
# https://raw.githubusercontent.com/edx/configuration/master/playbooks/roles/certs/files/example-private-key.txt
CERT_KEY_ID = 'FEF8D954'
# or leave blank to skip gpg signing
# CERT_KEY_ID = ''

# Specify the default name of the certificate PDF
CERT_FILENAME = 'Certificate.pdf'

# Specify these credentials before running the test suite
# or ensure that your .boto file has write permission
# to the bucket.
CERT_AWS_ID = None
CERT_AWS_KEY = None
# Region of CERT_BUCKET. boto2 resolved this implicitly and fell back to the
# classic us-east-1 endpoint; boto3 has no such fallback, so the default here
# reproduces the old behaviour and env.json can override it per deployment.
CERT_AWS_REGION = 'us-east-1'
# Base URL of the S3 service. `None` means "the real AWS endpoint for CERT_AWS_REGION", which is
# boto3's own default and therefore leaves production behaviour untouched. A development stack
# points this at a local S3-compatible server, e.g. http://localstack:4566 — see
# devstack docker/py313/README.md for the endpoint contract.
CERT_AWS_ENDPOINT = None
# Update this with your bucket name
CERT_BUCKET = ''
# Directory holding the course-wide fallback ``certificate-template.pdf``. This used
# to be a literal inside gen_cert.py, which meant the generator could only run on a
# host that already had the platform checkout at that exact path.
CERT_TEMPLATE_DIR = '/edx/app/edxapp/edx-platform/lms/static/certificates'
# Where the DFSCleaner tool looks for legacy artefacts. Certificates are no longer published here;
# the local web-root destination was removed once the storage migration to S3 completed.
CERT_WEB_ROOT = '/var/tmp'
S3_VERIFY_PATH = 'cert'

# A knob to control what certs are called, some places have restrictions on the
# word 'certificate'
CERTS_ARE_CALLED = 'certificate'
CERTS_ARE_CALLED_PLURAL = 'certificates'

# Programmatic disclaimer text
CERTS_SITE_DISCLAIMER_TEXT = ''

# These are initialized below, after the environment is read
CERT_URL = ''
CERT_DOWNLOAD_URL = ''
CERT_VERIFY_URL = ''

# This is how long in seconds the cert agent will sleep before polling the queue again.
QUEUE_POLL_FREQUENCY = 5

# load settings from env.json and auth.json
if os.path.isfile(ENV_ROOT / "env.json"):
    with open(ENV_ROOT / "env.json") as env_file:
        ENV_TOKENS = json.load(env_file)
    TMP_GEN_DIR = ENV_TOKENS.get('TMP_GEN_DIR', '/tmp/certificates/')
    QUEUE_NAME = ENV_TOKENS.get('QUEUE_NAME', 'test-pull')
    QUEUE_URL = os.environ.get('QUEUE_URL') or ENV_TOKENS.get('QUEUE_URL', 'https://stage-xqueue.edx.org')
    QUEUE_POLL_FREQUENCY = ENV_TOKENS.get('QUEUE_POLL_FREQUENCY', QUEUE_POLL_FREQUENCY)
    CERT_GPG_DIR = ENV_TOKENS.get('CERT_GPG_DIR', CERT_GPG_DIR)
    CERT_KEY_ID = ENV_TOKENS.get('CERT_KEY_ID', CERT_KEY_ID)
    CERT_BUCKET = ENV_TOKENS.get('CERT_BUCKET', CERT_BUCKET)
    CERT_FILENAME = ENV_TOKENS.get('CERT_FILENAME', CERT_FILENAME)
    CERT_URL = ENV_TOKENS.get('CERT_URL', '')
    CERT_DOWNLOAD_URL = ENV_TOKENS.get('CERT_DOWNLOAD_URL', "")
    CERT_VERIFY_URL = ENV_TOKENS.get('CERT_VERIFY_URL', "")
    CERT_WEB_ROOT = ENV_TOKENS.get('CERT_WEB_ROOT', CERT_WEB_ROOT)
    S3_VERIFY_PATH = ENV_TOKENS.get('S3_VERIFY_PATH', S3_VERIFY_PATH)
    CERTS_ARE_CALLED = ENV_TOKENS.get('CERTS_ARE_CALLED', CERTS_ARE_CALLED)
    CERTS_ARE_CALLED_PLURAL = ENV_TOKENS.get('CERTS_ARE_CALLED_PLURAL', CERTS_ARE_CALLED_PLURAL)
    CERTS_SITE_DISCLAIMER_TEXT = ENV_TOKENS.get('CERT_SITE_DISCLAIMER_TEXT', CERTS_SITE_DISCLAIMER_TEXT)
    LOG_DIR = ENV_TOKENS.get('LOG_DIR', '/var/tmp')
    local_loglevel = ENV_TOKENS.get('LOCAL_LOGLEVEL', 'INFO')
    LOGGING_DEV_ENV = ENV_TOKENS.get('LOGGING_DEV_ENV', True)
    LOGGING = get_logger_config(LOG_DIR,
                                logging_env=ENV_TOKENS.get('LOGGING_ENV', 'dev'),
                                local_loglevel=local_loglevel,
                                debug=False,
                                dev_env=LOGGING_DEV_ENV,
                                service_variant=os.environ.get('SERVICE_VARIANT', None))
    CERT_PRIVATE_DIR = ENV_TOKENS.get('CERT_PRIVATE_DIR', CERT_PRIVATE_DIR)

# The base URLs used to reach published certificates.
#
# These used to switch on S3_UPLOAD. That flag is gone: S3 is the only destination, and which
# S3-compatible service it is comes from CERT_AWS_ENDPOINT. That single value also decides the URL
# shape, which is why the derivation is expressed in terms of it rather than a second flag:
#
#   CERT_AWS_ENDPOINT = None        real AWS, virtual-host style: <bucket>.s3.amazonaws.com
#   CERT_AWS_ENDPOINT = <url>       a local endpoint, path-style:  <url>/<bucket>/<key>
#
# A path-style endpoint cannot be expressed as '<bucket>.s3.amazonaws.com', so a deployment that
# sets one must configure CERT_DOWNLOAD_URL explicitly. devstack does.
#
# The derivation runs *after* auth.json is read below, because CERT_AWS_ENDPOINT and CERT_BUCKET
# both come from there. Placing it before would always see their defaults and derive a
# virtual-host URL for a local endpoint.
_UNSET = object()


def _derived_s3_url(scheme, bucket=_UNSET, endpoint=_UNSET):
    """Virtual-host-style URL for the bucket, or None when that shape does not apply.

    `endpoint=None` means "real AWS", which is a meaningful value, so the parameters default to a
    private sentinel rather than to None. Passing None for `endpoint` asks for the real-AWS shape;
    omitting it reads the module setting.
    """
    if bucket is _UNSET:
        bucket = CERT_BUCKET
    if endpoint is _UNSET:
        endpoint = CERT_AWS_ENDPOINT
    if not bucket or endpoint:
        return None
    return '{0}://{1}.s3.amazonaws.com'.format(scheme, bucket)


DEFAULT_ORG = "Some Institution"

if os.path.isfile(ENV_ROOT / "auth.json"):
    with open(ENV_ROOT / "auth.json") as env_file:
        ENV_TOKENS = json.load(env_file)
    QUEUE_USER = ENV_TOKENS.get('QUEUE_USER', 'lms')
    QUEUE_PASS = ENV_TOKENS.get('QUEUE_PASS')
    QUEUE_AUTH_USER = ENV_TOKENS.get('QUEUE_AUTH_USER', '')
    QUEUE_AUTH_PASS = ENV_TOKENS.get('QUEUE_AUTH_PASS', '')
    CERT_AWS_KEY = ENV_TOKENS.get('CERT_AWS_KEY', CERT_AWS_KEY)
    CERT_AWS_ID = ENV_TOKENS.get('CERT_AWS_ID', CERT_AWS_ID)
    CERT_AWS_REGION = ENV_TOKENS.get('CERT_AWS_REGION', CERT_AWS_REGION)
    CERT_AWS_ENDPOINT = ENV_TOKENS.get('CERT_AWS_ENDPOINT', CERT_AWS_ENDPOINT)
    CERT_TEMPLATE_DIR = ENV_TOKENS.get('CERT_TEMPLATE_DIR', CERT_TEMPLATE_DIR)
    DEFAULT_ORG = ENV_TOKENS.get('DEFAULT_ORG', DEFAULT_ORG)


# Only now are CERT_BUCKET and CERT_AWS_ENDPOINT known, so this is where the URL shape is decided.
#
# Precedence is **derivation first**, because that is what Python 2.7 actually did: both `CERT_URL`
# and `CERT_DOWNLOAD_URL` there are `'<scheme>://<bucket>.s3.amazonaws.com' if CERT_BUCKET and
# S3_UPLOAD else <configured>` -- the derived value replaces a configured one unconditionally. That is
# also why the APAC `env.json`, which carries a stale `http://localhost:18090` for all three, still
# publishes correct download links: the stale value never reached the output.
#
# `CERT_VERIFY_URL` was the one written the other way round (`configured or derived`), so it was the
# only value that leaked its stale configured URL into the artefact -- and it is the one printed into
# the PDF body and into `valid.html`, the link a reader clicks to check a certificate. Writing all
# three the same way fixes that without touching the other two: the derived value is identical in both
# spellings whenever the bucket is set and the endpoint is real AWS, which is the production
# arrangement.
#
# A consequence to state plainly: a configured URL does not take effect. That is unchanged behaviour
# (under 2.7 the first two were already overridden, and `CERT_VERIFY_URL` produced a broken link), but
# it does mean a CDN or custom hostname needs a code change rather than a setting. Recorded rather
# than fixed here, because a third precedence rule is a larger decision than this port.
CERT_URL = _derived_s3_url('http') or CERT_URL
# This is the base URL that will be displayed to the user in the dashboard
# It's different than CERT_URL because because CERT_URL will not have a valid
# SSL certificate. # FIXME: confirm whether this is true
CERT_DOWNLOAD_URL = _derived_s3_url('https') or CERT_DOWNLOAD_URL
CERT_VERIFY_URL = _derived_s3_url('http') or CERT_VERIFY_URL


# Use the custom CERT_PRIVATE_DIR for paths to the
# template sub directory and the cert data config

TEMPLATE_DIR = os.path.join(CERT_PRIVATE_DIR, TEMPLATE_DATA_SUBDIR)

with open(os.path.join(CERT_PRIVATE_DIR, CERT_DATA_FILE)) as f:
    # Text mode already decodes; safe_load refuses arbitrary ``!!python`` tags and
    # satisfies PyYAML 6, where the Loader argument became mandatory.
    CERT_DATA = yaml.safe_load(f.read())
