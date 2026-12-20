"""Verify and package normalized records; never publish HTML caches or raw review lines."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from common import checked_row
from crawl import canonical, CATEGORIES


def validate(root, mode):
    stats_path = root / (mode + '_stats.json')
    recipes_path = root / (mode + '_recipes.jsonl')
    s = json.loads(stats_path.read_text(encoding='utf-8'))
    raw = recipes_path.read_bytes()
    if s.get('mode') != mode or not s.get('complete') or not raw:
        raise ValueError('Crawl has not completed or yielded no records')
    if hashlib.sha256(raw).hexdigest() != s['recipes_sha256']:
        raise ValueError('Dataset hash does not match crawl stats')
    ids, names, classes = set(), set(), collections.Counter()
    rows = [json.loads(line) for line in raw.decode('utf-8').splitlines()]
    for r in rows:
        assert set(r) == {'url', 'title', 'categories', 'fetched_at', 'ingredients'}
        assert r['url'] == canonical(r['url']) and '/wiki/Cookbook:' in r['url'] and r['url'] not in ids
        assert 1 <= len(r['categories']) == len(set(r['categories'])) and set(r['categories']) <= set(CATEGORIES)
        assert r['ingredients'] == sorted(set(r['ingredients']))
        checked_row(r)
        ids.add(r['url'])
        names.update(r['ingredients'])
        classes.update(r['categories'])
    assert s['accepted'] == len(rows) and s['distinct_ingredients'] == len(names)
    assert sum(s['status_counts'].values()) == s['attempted']
    return s, classes


def package(source, output, mode):
    s, classes = validate(source, mode)
    sources = [Path(__file__).with_name('DATA_ATTRIBUTION.md'), source / (mode + '_recipes.jsonl'),
               source / (mode + '_stats.json')]
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as z:
        for p in sources:
            z.write(p, p.name)
    with ZipFile(output) as z:
        if z.testzip() is not None:
            raise IOError('ZIP failed CRC check')
    print(json.dumps({'recipes': s['accepted'], 'distinct_ingredients': s['distinct_ingredients'],
                      'class_counts_multi_label': dict(classes), 'sha256': s['recipes_sha256']}, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--mode', choices=['pilot', 'full'], required=True)
    args = ap.parse_args()
    package(args.input, args.output, args.mode)


if __name__ == '__main__':
    main()
