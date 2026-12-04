#!/usr/bin/env python3
"""Compare certificate PDFs produced by the Python 2 baseline against the Python 3 build.

Two independent signals per page:

  * pixel diff   - catches font substitution, glyph coverage, antialiasing
  * word bbox    - catches layout drift, reported in points (1 mm == 2.8346 pt)

Both PDFs are rasterised in the same process with the same settings, so the archived
reference only has to be the original PDF.

Verdicts, in order of evaluation:

  DRIFT           word bounding box moved further than --tolerance-pt
  RENDER_CHANGED  layout held, but pixels changed hard (glyph or font substitution)
  TEXT_MISMATCH   the extracted text itself differs
  IDENTICAL       zero displacement, zero differing pixels
  ACCEPTABLE      only faint antialiasing noise

Exit code 0 when every pair is IDENTICAL or ACCEPTABLE, 1 on any other verdict,
2 when a reference PDF has no candidate counterpart.
"""
import argparse
import json
import sys
from pathlib import Path

TOLERANCES_PT = {'identical': 0.1, 'acceptable': 2.8346}
ANTIALIAS_CHANNEL_LIMIT = 64


def _words(page):
    return [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text('words')]


def compare_pdf(ref_path, new_path, dpi, tolerance_pt, pixel_budget):
    import pymupdf
    from PIL import Image, ImageChops

    ref = pymupdf.open(ref_path)
    new = pymupdf.open(new_path)
    result = {
        'reference': str(ref_path),
        'candidate': str(new_path),
        'reference_pages': ref.page_count,
        'candidate_pages': new.page_count,
        'pages': [],
    }
    if ref.page_count != new.page_count:
        result['verdict'] = 'PAGE_COUNT_MISMATCH'
        return result

    worst_word_delta = 0.0
    worst_pixel_count = 0
    worst_pixel_max = 0

    for index in range(ref.page_count):
        ref_page, new_page = ref[index], new[index]
        page = {'page': index + 1}

        scale = dpi / 72.0
        matrix = pymupdf.Matrix(scale, scale)
        ref_img = Image.frombytes(
            'RGB', tuple(int(v) for v in [ref_page.rect.width * scale, ref_page.rect.height * scale]),
            ref_page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB).samples)
        new_img = Image.frombytes(
            'RGB', tuple(int(v) for v in [new_page.rect.width * scale, new_page.rect.height * scale]),
            new_page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB).samples)

        if ref_img.size != new_img.size:
            page.update(pixel_size_mismatch=[ref_img.size, new_img.size])
            page['word_delta_pt'] = None
            result['pages'].append(page)
            result['verdict'] = 'RASTER_SIZE_MISMATCH'
            return result

        diff = ImageChops.difference(ref_img, new_img)
        histogram = diff.convert('L').histogram()
        differing = sum(histogram[1:])
        significant = sum(histogram[8:])
        maximum = max(i for i, count in enumerate(histogram) if count)
        box = diff.getbbox()

        page['pixels'] = ref_img.size[0] * ref_img.size[1]
        page['differing_pixels'] = differing
        page['significant_pixels'] = significant
        page['max_channel_diff'] = maximum
        page['diff_bbox'] = box

        ref_words, new_words = _words(ref_page), _words(new_page)
        if len(ref_words) != len(new_words):
            page['word_count'] = [len(ref_words), len(new_words)]
            page['word_delta_pt'] = None
            result['pages'].append(page)
            result['verdict'] = 'WORD_COUNT_MISMATCH'
            return result

        delta = 0.0
        for a, b in zip(ref_words, new_words):
            if a[4] != b[4]:
                page['first_text_mismatch'] = [a[4], b[4]]
                result['pages'].append(page)
                result['verdict'] = 'TEXT_MISMATCH'
                return result
            delta = max(delta, max(abs(a[i] - b[i]) for i in range(4)))
        page['word_delta_pt'] = round(delta, 4)
        page['word_delta_mm'] = round(delta / 2.8346, 3)

        worst_word_delta = max(worst_word_delta, delta)
        worst_pixel_count = max(worst_pixel_count, significant)
        worst_pixel_max = max(worst_pixel_max, maximum)
        result['pages'].append(page)

    result['worst_word_delta_pt'] = round(worst_word_delta, 4)
    result['worst_significant_pixels'] = worst_pixel_count
    result['worst_max_channel_diff'] = worst_pixel_max

    if worst_word_delta > tolerance_pt:
        verdict = 'DRIFT'
    elif worst_pixel_count > pixel_budget and worst_pixel_max > ANTIALIAS_CHANNEL_LIMIT:
        verdict = 'RENDER_CHANGED'
    elif worst_word_delta <= TOLERANCES_PT['identical'] and worst_pixel_count == 0:
        verdict = 'IDENTICAL'
    else:
        verdict = 'ACCEPTABLE'
    result['verdict'] = verdict
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('reference', type=Path, help='PDF directory produced before the upgrade')
    parser.add_argument('candidate', type=Path, help='PDF directory produced after the upgrade')
    parser.add_argument('--dpi', type=int, default=150,
                        help='rasterisation resolution for both sides (default: 150)')
    parser.add_argument('--tolerance-pt', type=float, default=TOLERANCES_PT['acceptable'],
                        help='largest accepted word displacement in points (default: 1 mm)')
    parser.add_argument('--pixel-budget', type=int, default=64,
                        help='differing pixels tolerated while still calling the page '
                             'ACCEPTABLE when no pixel changed by more than '
                             f'{ANTIALIAS_CHANNEL_LIMIT} channel levels (default: 64)')
    parser.add_argument('--json', type=Path, help='write the full result tree here')
    args = parser.parse_args(argv)

    if not args.reference.is_dir() or not args.candidate.is_dir():
        parser.error('both arguments must be directories')

    names = sorted(p.name for p in args.reference.glob('*.pdf'))
    if not names:
        parser.error('no reference PDFs found')
    missing = [n for n in names if not (args.candidate / n).exists()]
    if missing:
        print('missing from candidate directory: ' + ', '.join(missing), file=sys.stderr)
        return 2

    results, failed = [], 0
    for name in names:
        result = compare_pdf(args.reference / name, args.candidate / name,
                             args.dpi, args.tolerance_pt, args.pixel_budget)
        results.append(result)
        if result['verdict'] not in ('IDENTICAL', 'ACCEPTABLE'):
            failed += 1
        print('{:<58} {:>16}  {:>9}  {:>7}'.format(
            name, result['verdict'],
            result.get('worst_word_delta_pt', 'n/a'),
            result.get('worst_significant_pixels', 'n/a')))

    if args.json:
        args.json.write_text(json.dumps(results, indent=2, default=str))
    print('\n{}/{} pairs accepted'.format(len(names) - failed, len(names)))
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
