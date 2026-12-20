"""Spark RDD implementation of item-pair rules and same-fold Top-5 evaluation."""
import argparse
import json
from pathlib import Path

from common import checked_row, direction, hidden, pairs, predict, split_recipes


def encode(item):
    return json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False)


def rule_dict(r):
    return dict(zip(('antecedent', 'consequent', 'pair_count', 'support', 'confidence', 'lift'), r))


def build_counts(train, partitions):
    singles = train.flatMap(lambda row: ((a, 1) for a in row['ingredients'])).reduceByKey(
        lambda a, b: a + b, numPartitions=partitions)
    cooccurrences = train.flatMap(lambda row: ((pair, 1) for pair in pairs(row['ingredients']))).reduceByKey(
        lambda a, b: a + b, numPartitions=partitions)
    return singles, cooccurrences


def build_rules(singles, cooccurrences, total, partitions, min_pair, min_lift):
    # Join first on the left ingredient, then on the right ingredient. Neither
    # the pair table nor the join tables are materialized on the driver.
    by_left = cooccurrences.filter(lambda x: x[1] >= min_pair).map(lambda x: (x[0][0], (x[0][1], x[1])))
    by_right = by_left.join(singles, partitions).map(lambda x: (x[1][0][0], (x[0], x[1][0][1], x[1][1])))
    return by_right.join(singles, partitions).flatMap(lambda x: two_directions(x, total)).filter(lambda r: r[5] >= min_lift)


def two_directions(record, total):
    b, ((a, pair_n, count_a), count_b) = record
    return (direction(a, b, pair_n, count_a, count_b, total), direction(b, a, pair_n, count_b, count_a, total))


def eval_queries(row, seed):
    target = hidden(row, seed)
    return ((ingredient, row['url']) for ingredient in row['ingredients'] if ingredient != target)


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def metrics(predictions):
    totals = predictions.map(lambda r: (1, int(r['rules_hit']), int(r['popular_hit']),
                                        int(r['covered']), int(r['unseen']))).fold((0, 0, 0, 0, 0), add)
    n, rule, pop, covered, unseen = totals
    return {'test_evaluated': n, 'rules_hits': rule, 'popular_hits': pop,
            'rules_hit_at_5': rule / n, 'popular_hit_at_5': pop / n,
            'rule_coverage': covered / n, 'unseen_target_rate': unseen / n}


def emit(sc, args, rules, predictions, summary):
    outputs = {'rules': rules.map(rule_dict), 'predictions': predictions, 'summary': sc.parallelize([summary], 1)}
    if args.driver_output:
        # Intended only for local diagnostics (e.g. Windows without Hadoop's native DLL).
        root = Path(args.output)
        root.mkdir(parents=True, exist_ok=False)
        for name, rdd in outputs.items():
            with (root / (name + '.jsonl')).open('w', encoding='utf-8', newline='\n') as stream:
                for item in rdd.toLocalIterator():
                    stream.write(encode(item) + '\n')
    else:
        for name, rdd in outputs.items():
            rdd.map(encode).saveAsTextFile(args.output.rstrip('/') + '/' + name)


def run(sc, args):
    rows = sc.textFile(args.input, args.partitions).filter(lambda x: x.strip()).map(json.loads).map(checked_row).cache()
    # Only the capped course-size metadata is gathered, to put duplicates and
    # name variants into the same split. Pair mining and evaluation remain RDD jobs.
    metadata = rows.map(lambda r: {k: r[k] for k in ('url', 'title', 'ingredients')}).take(10001)
    if len(metadata) > 10000:
        raise ValueError('Course split capped at 10,000 recipes')
    test_ids, groups = split_recipes(metadata, args.seed)
    membership = sc.broadcast(test_ids)
    training_count = len(metadata) - len(test_ids)
    train = rows.filter(lambda row: row['url'] not in membership.value).cache()
    test = rows.filter(lambda row: row['url'] in membership.value).cache()
    s, p = build_counts(train, args.partitions)
    s.persist()
    ordered = s.sortBy(lambda x: (-x[1], x[0]), numPartitions=args.partitions).keys().collect()
    pop = sc.broadcast(ordered)
    rules = build_rules(s, p, training_count, args.partitions, args.min_pair, args.min_lift).cache()
    seed = args.seed
    matches = test.flatMap(lambda r: eval_queries(r, seed)).join(rules.map(lambda r: (r[0], r)), args.partitions)
    candidates = matches.values().groupByKey(args.partitions)
    predictions = test.map(lambda r: (r['url'], r)).leftOuterJoin(candidates, args.partitions).values().map(
        lambda x: predict(x[0], x[1] or (), pop.value, seed)).cache()
    summary = metrics(predictions)
    summary.update({'provenance': args.provenance, 'input': args.input, 'train_recipes': training_count,
                    'test_recipes': len(test_ids), 'recipe_groups': groups, 'distinct_train_ingredients': len(ordered),
                    'rules': rules.count(), 'min_pair': args.min_pair, 'min_lift': args.min_lift,
                    'seed': seed, 'partitions_requested': args.partitions, 'input_partitions': rows.getNumPartitions(),
                    'spark_app_id': sc.applicationId, 'spark_version': sc.version, 'spark_master': sc.master})
    emit(sc, args, rules, predictions, summary)
    print('COOKBOOK_SUMMARY ' + encode(summary), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', required=True, help='Spark path to UTF-8 JSONL')
    ap.add_argument('--output', required=True, help='New output directory, not used before')
    ap.add_argument('--partitions', type=int, default=4)
    ap.add_argument('--min-pair', type=int, default=5)
    ap.add_argument('--min-lift', type=float, default=1.2)
    ap.add_argument('--seed', type=int, default=20261127)
    ap.add_argument('--provenance', choices=['fixture', 'pilot', 'full'], required=True)
    ap.add_argument('--driver-output', action='store_true', help='Local diagnostic only; production writes Spark result partitions')
    args = ap.parse_args()
    if args.partitions < 1 or args.min_pair < 1 or args.min_lift < 0:
        ap.error('Invalid partition or rule thresholds')
    if args.driver_output and args.provenance != 'fixture':
        ap.error('--driver-output is for fixture smoke tests only')
    from pyspark import SparkConf, SparkContext
    sc = SparkContext(conf=SparkConf().setAppName('CookbookIngredientRules-' + args.provenance))
    sc.setLogLevel('WARN')
    try:
        run(sc, args)
    finally:
        sc.stop()


if __name__ == '__main__':
    main()
