"""Offline contract checks; FakeRDD exercises the wiring, not the PySpark runtime."""
import collections
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import crawl
from spark_rules import build_counts, build_rules
from test_core import HTML


class FakeRDD:
    def __init__(self, rows):
        self.rows = list(rows)

    def map(self, op):
        return FakeRDD(op(x) for x in self.rows)

    def flatMap(self, op):
        return FakeRDD(y for x in self.rows for y in op(x))

    def filter(self, op):
        return FakeRDD(x for x in self.rows if op(x))

    def reduceByKey(self, op, numPartitions=1):
        output = [{} for _ in range(numPartitions)]
        for key, v in self.rows:
            part = output[hash(key) % numPartitions]
            part[key] = op(part[key], v) if key in part else v
        return FakeRDD(x for part in output for x in part.items())

    def join(self, other, numPartitions=1):
        right = collections.defaultdict(list)
        for k, v in other.rows:
            right[k].append(v)
        return FakeRDD((k, (v, w)) for k, v in self.rows for w in right[k])


class RDDContract(unittest.TestCase):
    def test_rules_match_hand_math_and_partition_count(self):
        data = FakeRDD({'ingredients': list(x)} for x in ('AB', 'AB', 'AC', 'C'))
        results = []
        for n in (1, 4):
            counts, pairs = build_counts(data, n)
            rules = build_rules(counts, pairs, 4, n, 1, 1)
            results.append(sorted(rules.rows))
        self.assertEqual(results[0], results[1])
        self.assertIn(('A', 'B', 2, 0.5, 2/3, 4/3), results[0])
        self.assertIn(('B', 'A', 2, 0.5, 1.0, 4/3), results[0])
        self.assertNotIn(('A', 'C'), {(r[0], r[1]) for r in results[0]})


class FakeFetcher:
    def __init__(self, folder, *ignored):
        folder.mkdir(parents=True, exist_ok=True)
        self.requests = self.hits = 0

    def load_robots(self):
        pass

    def fetch(self, url):
        self.requests += 1
        if url == crawl.CATEGORY_INDEX:
            body = '<div id="mw-subcategories"><a href="/wiki/Category:Recipes_for_soups">Soups</a></div>'
        elif 'Category:' in url:
            body = '<div id="mw-pages"><a href="/wiki/Cookbook:Test_Recipe">Recipe</a></div>'
        else:
            body = HTML
        return body, {'url': url, 'fetched_at': '2026-11-27T00:00:00+00:00'}


class CrawlContract(unittest.TestCase):
    def test_dedup_preserve_categories_and_hash(self):
        with tempfile.TemporaryDirectory() as out, patch.object(crawl, 'Fetcher', FakeFetcher):
            output = Path(out)
            crawl.crawl(output, 'unused', 'full', 2)
            rows = (output / 'full_recipes.jsonl').read_bytes()
            row = json.loads(rows)
            stats = json.loads((output / 'full_stats.json').read_text(encoding='utf-8'))
            self.assertEqual(len(row['categories']), 10)
            self.assertTrue(stats['complete'])
            self.assertEqual(stats['accepted'], 1)
            self.assertEqual(stats['recipes_sha256'], hashlib.sha256(rows).hexdigest())
            self.assertIn('Recipes_for_soups', stats['categories']['soup']['url'])
