# Verification tools

Two tools used by the Python 3.13 upgrade plan for this pipeline. They live here because both act on this
repository's renderer: they cannot run without `gen_cert.py`, and keeping them elsewhere would let them drift
from the code they measure.

The plan itself is `docs/py313/certificates-pipeline-py313-upgrade-2026-11-24.md` in
`Learningtribes/triboo-doc` (branch `py3-xqueue`).

| Tool | Interpreter | Purpose |
| --- | --- | --- |
| `baseline_capture_py2.py` | **Python 2.7 only** | Renders the reference PDFs on the current Python 2 host, before any upgrade work |
| `pdf_baseline_compare.py` | Python 3 | Compares those reference PDFs against the Python 3 build's output |

## Why the capture must run first

The reference set is the only durable record of how this renderer draws today. Once the host moves to
Python 3 with `reportlab` 5.x, that output can no longer be reproduced on it. The comparison is the only
thing that detects silent rendering defects — a changed glyph, a shifted word, a substituted font — because
none of those raise an error or fail a unit test.

Capture on a host whose renderer matches production. Confirm `reportlab` is 3.1.44 and that the fonts and
blank PDFs under `template_data/` hash identically to production before trusting the result.

## Capture

Run from the repository root, on the Python 2 certificate host:

```bash
CERT_PRIVATE_DIR=/edx/app/certs/certificates \
    ./venvs/certs/bin/python tools/baseline_capture_py2.py \
        /var/tmp/baseline-py2 'course-v1:Org+Course+Run' \
        /edx/app/edxapp/themes/<theme>/lms/static/certificates/certificate-template.pdf \
        --pdf-info pdf_info.json
```

`<out-dir>/names.tsv` must hold `slug<TAB>full name` per line. Capture **twice**: once with `--pdf-info` and
once without, because production uses both renderers — the learner site is database-driven, the preview site
and every non-site issuance path use the default layout.

`--no-sign` exists for smoke tests only. The production baseline keeps signing enabled, because the detached
signature and the verification page are part of what the comparison covers.

## Compare

On any Python 3 host with `pymupdf` and `pillow`:

```bash
python3 tools/pdf_baseline_compare.py baseline-py2 after-py3 --json report.json
```

Exit code 0 means every pair was `IDENTICAL` or `ACCEPTABLE`. Verdicts, in order of evaluation: `DRIFT`
(word bounding box moved beyond `--tolerance-pt`), `RENDER_CHANGED` (layout held, pixels changed hard),
`TEXT_MISMATCH`, `PAGE_COUNT_MISMATCH`, `IDENTICAL`, `ACCEPTABLE` (faint antialiasing noise only).

Record the provenance of each capture — host, `reportlab` version, template sha256, names, issued date,
whether `pdf_info` was used. A baseline whose inputs are unknown cannot be compared against anything.
