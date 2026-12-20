"""Generate two provenance-labeled PNGs from collected Spark result files."""
import argparse
import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def records(directory, name):
    p = directory / (name + '.jsonl')
    paths = [p] if p.is_file() else sorted((directory / name).glob('part-*'))
    if not paths:
        raise FileNotFoundError('Missing result: ' + name)
    for path in paths:
        with path.open(encoding='utf-8-sig') as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)


def canvas(head, explanation, mode):
    im = Image.new('RGB', (1200, 610), '#ffffff')
    draw = ImageDraw.Draw(im)
    font = lambda n: ImageFont.load_default(size=n)
    draw.rounded_rectangle([35, 29, 1165, 580], radius=18, fill='#f4f7fa')
    draw.text((82, 69), head, fill='#152a40', font=font(46))
    draw.text((84, 130), explanation, fill='#40566d', font=font(24))
    labels = {'full': 'WIKIBOOKS FULL CRAWL', 'fixture': 'TEST FIXTURE ONLY', 'pilot': 'PILOT DATA ONLY',
              'reference-full': 'WIKIBOOKS FULL CRAWL | SERIAL CHECK ONLY',
              'reference-pilot': 'PILOT DATA | SERIAL CHECK ONLY', 'reference-fixture': 'TEST FIXTURE | SERIAL CHECK ONLY'}
    flag = labels[mode]
    draw.text((84, 529), flag, fill='#415b74', font=font(21))
    return im, draw, font


def charts(results, out):
    summary, = list(records(results, 'summary'))
    mode = summary['provenance']
    out.mkdir(parents=True, exist_ok=True)
    im, dr, f = canvas('Which method finds the hidden ingredient?',
                       'Test recipes: {}   |   Coverage before fallback: {:.1%}'.format(
                           summary['test_evaluated'], summary['rule_coverage']), mode)
    x0, x1 = 370, 1060
    for i in range(6):
        x = round(x0 + (x1 - x0) * i / 5)
        dr.line((x, 191, x, 420), fill='#c9d7e4', width=2)
        dr.text((x, 444), '{}%'.format(20 * i), fill='#40566d', font=f(20), anchor='mt')
    for label, key, y, color in [('Association rules', 'rules_hit_at_5', 240, '#145da0'),
                                 ('Popularity', 'popular_hit_at_5', 345, '#39746e')]:
        fraction = summary[key]
        dr.text((89, y + 14), label, fill='#15304b', font=f(27))
        xp = round(x0 + (x1 - x0) * fraction)
        if xp > x0:
            dr.rounded_rectangle((x0, y, xp, y + 50), radius=7, fill=color)
        # Keep even a 100% label visible.
        if fraction > .85:
            dr.text((xp - 10, y + 14), '{:.1%}'.format(fraction), fill='#ffffff', font=f(23), anchor='rt')
        else:
            dr.text((xp + 10, y + 14), '{:.1%}'.format(fraction), fill='#152a40', font=f(23))
    im.save(out / 'hit_rate.png')

    rules = sorted(records(results, 'rules'), key=lambda r: (-r['pair_count'], -r['lift'], -r['confidence'],
                                                              r['antecedent'], r['consequent']))
    im, dr, f = canvas('A frequent ingredient pairing', 'Selected by training co-occurrence, then lift and confidence.', mode)
    if not rules:
        dr.text((86, 258), 'No rule met the preset thresholds.', fill='#40566d', font=f(34))
    else:
        best = rules[0]
        for label, x0, x1, item in [('IF PRESENT', 83, 495, 'antecedent'), ('THEN SUGGEST', 702, 1116, 'consequent')]:
            dr.rounded_rectangle((x0, 214, x1, 369), radius=16, fill='#dae8f5')
            dr.text((x0+25, 235), label, fill='#3f5971', font=f(19))
            wrapped = '\n'.join(textwrap.wrap(best[item], width=22))
            dr.multiline_text((x0+25, 275), wrapped, fill='#152a40', font=f(31), spacing=6)
        dr.line((533, 288, 654, 288), fill='#145da0', width=6)
        dr.polygon([(654, 275), (681, 288), (654, 301)], fill='#145da0')
        dr.text((84, 424), 'Co-occurrence: {}      Support: {:.1%}      Confidence: {:.1%}      Lift: {:.2f}x'.format(
            best['pair_count'], best['support'], best['confidence'], best['lift']), font=f(27), fill='#152a40')
    im.save(out / 'pairing.png')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    charts(args.results, args.out)


if __name__ == '__main__':
    main()
