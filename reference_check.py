"""Serial reference for checking cluster counts and metrics, not a Spark substitute."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

from common import checked_row, direction, pairs, predict, split_recipes, summarize
from crawl import jsonl


def run(rows, seed=20261127, min_pair=5, min_lift=1.2):
    rows = [checked_row(dict(row)) for row in rows]
    test_ids, groups = split_recipes(rows, seed)
    learn = [row for row in rows if row['url'] not in test_ids]
    test = sorted((row for row in rows if row['url'] in test_ids), key=lambda row: row['url'])
    single = collections.Counter(a for row in learn for a in row['ingredients'])
    joint = collections.Counter(ab for row in learn for ab in pairs(row['ingredients']))
    by_key = collections.defaultdict(list)
    accepted = []
    for (a, b), n in sorted(joint.items()):
        if n < min_pair:
            continue
        for first, second in ((a, b), (b, a)):
            r = direction(first, second, n, single[first], single[second], len(learn))
            if r[5] >= min_lift:
                by_key[first].append(r)
                accepted.append(r)
    popularity = sorted(single, key=lambda a: (-single[a], a))
    # predict excludes observed consequents; feed only rules for visible antecedents.
    from common import hidden
    predictions = []
    for row in test:
        answer = hidden(row, seed)
        candidates = (r for a in row['ingredients'] if a != answer for r in by_key.get(a, ()))
        predictions.append(predict(row, candidates, popularity, seed))
    sm = summarize(predictions)
    sm.update({'engine': 'serial-reference', 'train_recipes': len(learn), 'test_recipes': len(test),
               'recipe_groups': groups, 'distinct_train_ingredients': len(single), 'rules': len(accepted),
               'rules_hits': sum(x['rules_hit'] for x in predictions),
               'popular_hits': sum(x['popular_hit'] for x in predictions),
               'min_pair': min_pair, 'min_lift': min_lift, 'seed': seed})
    return sm, accepted, predictions


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--mode', choices=['fixture', 'pilot', 'full'], required=True)
    args = ap.parse_args()
    data = args.input.read_bytes()
    rows = [json.loads(line) for line in data.decode('utf-8-sig').splitlines() if line.strip()]
    sm, rules, predictions = run(rows)
    sm.update({'provenance': 'reference-' + args.mode, 'recipes_sha256': hashlib.sha256(data).hexdigest()})
    args.output.mkdir(parents=True, exist_ok=False)
    labels = ('antecedent', 'consequent', 'pair_count', 'support', 'confidence', 'lift')
    jsonl(args.output / 'summary.jsonl', [sm])
    jsonl(args.output / 'rules.jsonl', [dict(zip(labels, r)) for r in rules])
    jsonl(args.output / 'predictions.jsonl', predictions)
    print(json.dumps(sm, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
