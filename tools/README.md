# Verification tools

`pdf_baseline_compare.py` is the one tool kept here. It lives in this repository because it only acts on
the renderer's output: it cannot run meaningfully without the PDFs `gen_cert.py` produces, and keeping it
elsewhere would let it drift from the code it measures.

The plan it serves is `docs/py313/certificates-pipeline-py313-upgrade-2026-11-24.md` in
`Learningtribes/triboo-doc` (branch `py3-xqueue`).

| Tool | Interpreter | Purpose |
| --- | --- | --- |
| `pdf_baseline_compare.py` | Python 3 | Compares Python 2 reference PDFs against the Python 3 build's output |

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

## Where the capture tool went

`baseline_capture_py2.py` used to sit beside the comparison tool. It is not on this branch any more, for
two reasons:

* It is a Python 2.7 program that imports this repository's `gen_cert.py`, and `gen_cert.py` on
  `py3-master` is the Python 3 port: `StringIO`, `PyPDF2` and the old `create_and_upload()` signature it
  is written against are all gone. On this branch it raises `TypeError` before rendering anything, so
  leaving it here would advertise a tool that cannot run.
* Capturing the reference PDFs is a **Python 2 host** activity, and the upgrade plan (decision D42)
  records it as an operations concern outside the repository deliverable, not a gate for code work or
  merge.

The tool itself is not lost. The plan pins it to a specific commit, and that commit still contains the
working copy:

```bash
git show 33c4fb62:tools/baseline_capture_py2.py > /tmp/baseline_capture_py2.py
```

Run it with the Python 2.7 certificate host's interpreter, from a Python 2 checkout, with
`CERT_PRIVATE_DIR=/edx/app/certs/certificates`. The procedure — what to capture, how many times, which
mode — is §7.2 of the plan; the pinned commit is the one §7.2 names.

If a Python 2 baseline is ever needed again, port that script forward rather than re-deriving it: it
already encodes the two things that are easy to get wrong (building `CertificateGen` exactly as
`certificate_agent.py` does, and capturing both the `pdf_info` and the default layout).
