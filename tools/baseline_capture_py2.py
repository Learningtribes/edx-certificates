# -*- coding: utf-8 -*-
"""Render baseline certificate PDFs with the existing Python 2 agent (D10, §7.2).

Run this on the certificate host **before** any upgrade work. The output is the only
reference that can never be recreated once the host moves to Python 3.

Why not ``create_pdfs.py``: in this fork it cannot run. ``create_and_upload()`` gained
the required positional arguments ``username`` and ``employee_id``, and returns four
values instead of three, but ``create_pdfs.py`` was never updated for either change
(``tests/gen_cert_test.py`` has the same problem at three call sites).

What this tool does:

  * builds ``CertificateGen`` exactly as ``certificate_agent.py`` builds it,
  * calls ``create_and_upload()`` with ``upload=False`` so no S3 access happens,
  * with ``cleanup=False`` so the artefacts stay on disk,
  * copies each finished PDF to ``<out>/<slug>.pdf`` and records a manifest.

Two things the caller must get right, both taken from the LMS side in production:

  * ``--pdf-info`` selects the renderer. With it, layout comes from
    ``SiteConfiguration.cert_pdf_configs`` and the template from
    ``pdf_info['template_dir']`` (a platform theme directory). Without it, the
    hard-coded default layout runs and the template is read from
    ``/edx/app/edxapp/edx-platform/lms/static/certificates/``. Capture whichever
    production actually uses, and say which in PROVENANCE.md.
  * sentences inside ``pdf_info`` must be JSON (unicode) strings. Byte strings
    raise ``UnicodeEncodeError`` on a non-ASCII name.

Usage::

    CERT_PRIVATE_DIR=/edx/app/certs/certificates \\
        ./venvs/certs/bin/python tools/baseline_capture_py2.py \\
            <out-dir> <course-id> <template.pdf> \\
            [--pdf-info pdf_info.json] [--no-sign] [--issued-date '01 January, 2026']

``AGENT_REPO`` defaults to this file's repository root, so the tool works in place. Set it
only when running a copy from outside the checkout.

``<out-dir>/names.tsv`` must contain ``slug<TAB>full name`` per line. ``--no-sign``
is for smoke tests only: the production baseline must keep signing enabled, because
the signature and the verification page are part of what the comparison covers.
"""
from __future__ import print_function

import argparse
import codecs
import hashlib
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get('AGENT_REPO', REPO_ROOT))

import settings                      # noqa: E402  (path set above)
import gen_cert                      # noqa: E402
from gen_cert import CertificateGen, S3_CERT_PATH  # noqa: E402


def load_names(path):
    names = []
    with open(path) as handle:
        for line in handle:
            line = line.rstrip('\n')
            if not line or line.startswith('#'):
                continue
            slug, full_name = line.split('\t', 1)
            # decode here: these are UTF-8 bytes, and create_and_upload() encodes them
            # back for the filename, which fails if they are still byte strings.
            names.append((slug, full_name.decode('utf-8')))
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('out_dir')
    parser.add_argument('course_id')
    parser.add_argument('template_pdf')
    parser.add_argument('--pdf-info', help='JSON export of cert_pdf_configs, if production uses it')
    parser.add_argument('--issued-date', default='01 January, 2026')
    parser.add_argument('--no-sign', action='store_true',
                        help='skip signing; smoke tests only, never for the real baseline')
    args = parser.parse_args(argv)

    if args.no_sign:
        gen_cert.CERT_KEY_ID = ''

    pdf_info = None
    if args.pdf_info:
        with open(args.pdf_info) as handle:
            pdf_info = json.load(handle)

    out_dir = os.path.abspath(args.out_dir)
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    manifest = []
    for slug, full_name in load_names(os.path.join(out_dir, 'names.tsv')):
        cert = CertificateGen(
            args.course_id,
            args.template_pdf,
            aws_id=None,
            aws_key=None,
            dir_prefix=out_dir,
            long_course=None,
            pdf_info=pdf_info,
        )
        download_uuid, verify_uuid, _url, _png = cert.create_and_upload(
            full_name.encode('utf-8'),
            slug.encode('utf-8'),
            '000000',
            upload=False,
            cleanup=False,
            copy_to_webroot=False,
            issued_date=args.issued_date,
            json_date={'year': 2026, 'month': 1, 'day': 1},
        )

        produced_dir = os.path.join(out_dir, S3_CERT_PATH, download_uuid)
        produced = [name for name in os.listdir(produced_dir) if name.endswith('.pdf')]
        if len(produced) != 1:
            raise RuntimeError('expected one PDF in {}, found {}'.format(produced_dir, produced))
        destination = os.path.join(out_dir, slug + '.pdf')
        shutil.copyfile(os.path.join(produced_dir, produced[0]), destination)

        digest = hashlib.sha256(open(destination, 'rb').read()).hexdigest()
        manifest.append((slug, full_name, args.course_id, args.template_pdf,
                         produced[0], digest))
        print('{:<20} {:<28} {}'.format(slug, full_name.encode('utf-8'), digest[:16]))

    with codecs.open(os.path.join(out_dir, 'manifest.tsv'), 'w', 'utf-8') as handle:
        handle.write(u'slug\tname\tcourse_id\ttemplate\tgenerated_filename\tsha256\n')
        for row in manifest:
            handle.write(u'\t'.join(row) + u'\n')
    print('\n{} PDFs in {}'.format(len(manifest), out_dir))


if __name__ == '__main__':
    main()
