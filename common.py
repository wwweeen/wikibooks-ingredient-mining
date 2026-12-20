"""Shared, dependency-free rules; compatible with Python 3.7 (Spark 2.4)."""
import collections
import hashlib
import itertools
import math
import re
import unicodedata

ALIASES = {
    'scallions': 'green onion', 'scallion': 'green onion', 'spring onions': 'green onion',
    'spring onion': 'green onion', 'green onions': 'green onion', 'garlic cloves': 'garlic',
    'cloves garlic': 'garlic', 'all-purpose flour': 'all purpose flour',
    'plain flour': 'all purpose flour', 'confectioners sugar': 'powdered sugar',
    'icing sugar': 'powdered sugar', 'powdered sugar': 'powdered sugar',
    'eggs': 'egg', 'large eggs': 'egg', 'large egg': 'egg', 'bananas': 'banana',
    'onions': 'onion', 'carrots': 'carrot', 'tomatoes': 'tomato', 'potatoes': 'potato',
    'bell peppers': 'bell pepper', 'chocolate chips': 'chocolate chip',
    'self-rising flour': 'self-raising flour', 'whole egg': 'egg', 'white granulated sugar': 'granulated sugar',
    'nam pla': 'fish sauce', 'cloves of garlic': 'garlic', 'shallots': 'shallot', 'red chillies': 'red chili', 'red chilli': 'red chili',
    'a few drops of water': 'water', 'warm water': 'water', 'cold water': 'water',
}
UNITS = (r'(?:fluid ounces?|fl\s*\.?\s*oz\.?|tbsps?\.?|tbls?\.?|tsps?\.?|'
         r'tablespoons?|teaspoons?|cups?|cloves?|slices?|sticks?|pinches?|dashes?|'
         r'handfuls?|cans?|tins?|heads?|packages?|packets?|bunch(?:es)?|ounces?|'
         r'pounds?|grams?|kilograms?|millilit(?:er|re)s?|lit(?:er|re)s?|rings?|pieces?|each|ea\.?|ml|kg|g|l|oz|lbs?|t)')
NUMBER = r'\d+(?:[./]\d+)?(?:\s+\d+/\d+)?'
MEASURE = re.compile(r'^\s*' + NUMBER + r'(?:\s*(?:[-–—]|to)\s*' + NUMBER
                     + r')?\s*(?:(?:scant|heaping|heaped|level)\s+)?(?:' + UNITS + r'(?=\s|$)\s*)?(?:of\s+)?', re.I)
AMBIGUOUS = re.compile(r'\b(?:or|optional|substitut(?:e|ion)|to serve|for (?:the )?garnish|if desired)\b|/', re.I)


def normalize(raw):
    """Return (standardized ingredient or None, review reason or None)."""
    text = re.sub(r'(\d)([¼½¾⅓⅔⅛⅜⅝⅞])', r'\1 \2', raw)
    text = unicodedata.normalize('NFKC', text).lower().replace('⁄', '/')
    text = text.replace('’', "'").replace('\xa0', ' ')
    text = re.sub(r'\[\d+\]', '', text).strip(' \t*•;:')
    if re.search(r'\b(?:optional|to serve|for (?:the )?(?:garnish|serving)|if desired)\b', text):
        return None, 'optional'
    text = re.sub(r'\(\s*(?:(?:about|approx\.?|[~≈])\s*)?\d[^()]*\)', ' ', text)
    text = re.sub(r'^\s*(?:about|approximately|up to)\s+', '', text)
    text = MEASURE.sub('', text, count=1)
    text = re.sub(r'^(?:(?:finely|roughly|freshly)\s+)?(?:minced|chopped|diced|shredded|grated|sliced|melted|softened)\s+', '', text)
    text = re.sub(r'^(?:small|medium|large)\s+', '', text)
    text = re.sub(r'\s+for (?:making|kneading|frying)\b.*$', '', text)
    text = re.sub(r'^extra\s+', '', text)
    text = re.sub(r'\s*\(see notes?\)', '', text)
    text = text.replace('cilantro (coriander leaves)', 'cilantro')
    if text == 'nam pla (fish sauce)':
        text = 'fish sauce'
    # A table may contain only the ingredient name, already stripped of units.
    text = re.sub(r'\s*,\s*(?:finely |roughly |freshly )?(?:chopped|minced|diced|sliced|shredded|'
                  r'grated|melted|softened|peeled|seeded|crushed|divided|sifted|beaten|separated|warmed|cut\b|to taste|'
                  r'at room temperature|for dusting).*$', '', text)
    text = re.sub(r'\s+to taste$', '', text).strip(' .,:;–—-')
    if AMBIGUOUS.search(text):
        return None, 'alternative_or_ambiguous'
    text = re.sub(r"(?<=\w)'(?=s\b)", '', text)
    text = re.sub(r'\s+', ' ', text)
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    if not text or len(text) > 55 or len(text.split()) > 7 or not re.fullmatch(r"[a-z][a-z0-9 &'\-]*", text):
        return None, 'unparsed_line'
    return ALIASES.get(text, text), None


def stable(*parts):
    return hashlib.sha256('\0'.join(str(part) for part in parts).encode('utf-8')).hexdigest()


def title_family(title):
    title = re.sub(r'\b(?:v(?:ersion)?\.?\s*)?(?:[ivx]{1,6}|\d+)\s*$|\s*\((?:variant|version)\b[^)]*\)\s*$',
                   '', title.strip().lower()).strip()
    return re.sub(r'[^\w]+', ' ', title).strip()


def split_recipes(rows, seed=20261127):
    """Union same title family OR identical ingredient set; split whole components."""
    rows = sorted(rows, key=lambda x: x['url'])
    ids = [row['url'] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate canonical URLs in JSONL')
    parents = list(range(len(rows)))
    seen = {}

    def root(x):
        while x != parents[x]:
            parents[x] = parents[parents[x]]
            x = parents[x]
        return x

    for i, row in enumerate(rows):
        keys = [('family', title_family(row['title'])), ('basket', tuple(sorted(row['ingredients'])))]
        for key in keys:
            if key not in seen:
                seen[key] = i
            else:
                parents[root(i)] = root(seen[key])
    groups = collections.defaultdict(list)
    for i, row in enumerate(rows):
        groups[root(i)].append(row['url'])
    ordered = sorted(groups.values(), key=lambda g: stable(seed, g[0]))
    if len(ordered) < 2:
        raise ValueError('Need at least two distinct recipe groups')
    target = max(1, round(0.2 * len(rows)))
    count = 0
    best = None
    for i, group in enumerate(ordered[:-1], 1):
        count += len(group)
        if best is None or abs(count - target) < best[0]:
            best = (abs(count - target), i)
    return {url for group in ordered[:best[1]] for url in group}, len(groups)


def basket(ingredients):
    return tuple(sorted(set(ingredients)))


def pairs(ingredients):
    return itertools.combinations(basket(ingredients), 2)


def direction(a, b, pair_n, count_a, count_b, total):
    return (a, b, pair_n, pair_n / total, pair_n / count_a,
            pair_n * total / (count_a * count_b))


def rule_rank(r):
    return (-r[4], -r[5], -r[2], r[1])


def hidden(row, seed):
    names = basket(row['ingredients'])
    return names[int(stable(seed, row['url'], 'hide'), 16) % len(names)]


def predict(row, candidates, popularity, seed):
    """Union directed candidates, retaining the best rule per consequent."""
    target = hidden(row, seed)
    observed = set(row['ingredients']) - {target}
    best = {}
    for r in candidates:
        if r[1] in observed:
            continue
        prev = best.get(r[1])
        if prev is None or rule_rank(r) < rule_rank(prev):
            best[r[1]] = r
    ranked = [r[1] for r in sorted(best.values(), key=rule_rank)[:5]]
    baseline = [a for a in popularity if a not in observed][:5]
    completed = ranked + [a for a in baseline if a not in ranked]
    completed = completed[:5]
    return {'url': row['url'], 'title': row['title'], 'hidden': target,
            'observed': sorted(observed), 'rule_only': ranked, 'rules_top5': completed,
            'popular_top5': baseline, 'rules_hit': target in completed,
            'popular_hit': target in baseline, 'covered': bool(ranked),
            'unseen': target not in popularity}


def summarize(predictions):
    n = len(predictions)
    return {'test_evaluated': n, **{name: sum(x[key] for x in predictions) / n if n else None
            for name, key in [('rules_hit_at_5', 'rules_hit'), ('popular_hit_at_5', 'popular_hit'),
                              ('rule_coverage', 'covered'), ('unseen_target_rate', 'unseen')]}}


def checked_row(row):
    if not all(isinstance(row.get(k), str) and row[k] for k in ('url', 'title')):
        raise ValueError('Invalid required recipe title or URL')
    raw = row.get('ingredients')
    if not isinstance(raw, list) or not all(isinstance(x, str) and x for x in raw):
        raise ValueError('Ingredients must be nonempty strings in a list')
    row['ingredients'] = list(basket(raw))
    if len(row['ingredients']) < 2:
        raise ValueError('Each accepted recipe needs at least two distinct ingredients')
    return row
