import collections
import unittest

from common import basket, direction, hidden, normalize, pairs, predict, split_recipes, title_family
from crawl import category_links, category_url, extract, locate_categories

HTML = '''<h1 id="firstHeading">Cookbook:Fixture soup</h1><div class="mw-parser-output">
<div class="mw-heading"><h2 id="Ingredients">Ingredients</h2><span class="mw-editsection">edit</span></div>
<ul><li>3 cloves <a>garlic</a>, minced<sup class="reference">[1]</sup></li>
<li>1½ cups scallions</li><li>Salt or pepper</li><li>For garnish<ul><li>Parsley</li></ul></li></ul>
<h3>Optional meat</h3><ul><li>Pork</li></ul>
<h3>Broth</h3><table><tr><th>Amount</th><th>Ingredient</th></tr>
<tr><td>50 g</td><td>onions</td></tr><tr><td>2 tsp</td><td>egg</td></tr></table>
<h2>Procedure</h2><ul><li>Do not use any extra ginger.</li></ul></div>'''


def row(url, title, *foods):
    return {'url': 'fixture:' + url, 'title': title, 'ingredients': list(foods)}


class CrawlerTest(unittest.TestCase):
    def test_link_scope(self):
        soup = category_url('soup')
        html = '''<a href="/wiki/Cookbook:Outside">Outside</a><div id="mw-pages">
        <a href="/wiki/Cookbook%3ASoup#Ingredients">A</a>
        <a href="/wiki/Cookbook:Soup">B</a><a href="/wiki/Cookbook:Another?x=1">C</a>
        <a href="https://evil.test/wiki/Cookbook:Foo">D</a><a href="/wiki/Help:Foo">E</a></div>'''
        self.assertEqual(category_links(html, soup), {'https://en.wikibooks.org/wiki/Cookbook:Soup'})

    def test_category_index_aliases(self):
        html = '<div id="mw-subcategories"><a href="/wiki/Category:Recipes_for_cakes">Cakes</a>' \
               '<a href="/wiki/Category:Casserole_recipes">Casseroles</a></div>'
        links = locate_categories(html)
        self.assertTrue(links['cake'].endswith('Recipes_for_cakes'))
        self.assertTrue(links['casserole'].endswith('Casserole_recipes'))
        self.assertTrue(links['pizza'].endswith('Recipes_for_pizza'))

    def test_list_table_optional_and_section_boundaries(self):
        title, names, lines, status = extract(HTML)
        self.assertEqual((title, status), ('Fixture soup', 'ok'))
        self.assertEqual(names, ['egg', 'garlic', 'green onion', 'onion'])
        self.assertEqual(collections.Counter(x['reason'] for x in lines),
                         {None: 4, 'optional_section': 2, 'alternative_or_ambiguous': 1})

    def test_missing_heading(self):
        self.assertEqual(extract(HTML.replace('>Ingredients<', '>Tools<'))[-1], 'missing_ingredients_heading')

    def test_pilot_quantity_and_preparation_examples(self):
        self.assertEqual(normalize('⅔ cup (~160 g) molasses'), ('molasses', None))
        self.assertEqual(normalize('1 scant cup white granulated sugar'), ('granulated sugar', None))
        self.assertEqual(normalize('¼ head napa cabbage, shredded'), ('napa cabbage', None))
        self.assertEqual(normalize('1 scallion, cut in 1 centimeter (0.39 in) dice'), ('green onion', None))
        self.assertEqual(normalize('1 ½ teaspoon ghee (for serving)'), (None, 'optional'))

    def test_alias_but_preserve_different_leaveners(self):
        names = [normalize(x)[0] for x in ['½ tsp baking soda', '1/2 tsp baking powder', '1 cup green onions']]
        self.assertEqual(names, ['baking soda', 'baking powder', 'green onion'])


class RulesTest(unittest.TestCase):
    def test_hand_count(self):
        baskets = ['AAB', 'AB', 'AC', 'CC']
        p = collections.Counter(pair for names in baskets for pair in pairs(names))
        s = collections.Counter(name for names in baskets for name in basket(names))
        rule = direction('A', 'B', p[('A', 'B')], s['A'], s['B'], len(baskets))
        self.assertEqual(rule[:4], ('A', 'B', 2, 0.5))
        self.assertAlmostEqual(rule[4], 2 / 3)
        self.assertAlmostEqual(rule[5], 4 / 3)

    def test_grouping_transitive_and_stable(self):
        a = row('a', 'Lemon Bread', 'lemon', 'bread')
        b = row('b', 'Lemon Bread II', 'lemon', 'egg')
        c = row('c', 'Lemon Toast', 'egg', 'lemon')
        others = [row(str(i), 'Dish ' + name, name, 'rice') for i, name in enumerate('alpha beta gamma delta eta omega'.split())]
        r1, n = split_recipes([a, b, c] + others, 19)
        r2, _ = split_recipes(list(reversed([a, b, c] + others)), 19)
        self.assertEqual(n, 7)
        self.assertEqual(r1, r2)
        self.assertIn(len({a['url'], b['url'], c['url']} & r1), (0, 3))
        self.assertEqual(title_family('Lemon Bread II'), title_family('Lemon Bread'))
        with self.assertRaises(ValueError):
            split_recipes([a, b, c])

    def test_fallback_no_observed_and_dedup(self):
        x = row('id', 'Sample', 'a', 'b', 'known')
        target = hidden(x, 19)
        observed = sorted(set(x['ingredients']) - {target})
        candidates = [(observed[0], target, 5, .1, .5, 2), (observed[1], target, 6, .1, .6, 3),
                      (observed[0], observed[1], 20, .2, .9, 4)]
        pop = observed + ['o', 'p', 'q', 'r', 's', target]
        result = predict(x, candidates, pop, 19)
        self.assertEqual(result['rule_only'], [target])
        self.assertEqual(result['rules_top5'], [target, 'o', 'p', 'q', 'r'])
        self.assertEqual(result['popular_top5'], ['o', 'p', 'q', 'r', 's'])
        self.assertTrue(result['rules_hit'])
        self.assertFalse(result['popular_hit'])
        self.assertFalse(predict(x, [], pop, 19)['covered'])

    def test_unseen_target_is_still_evaluated(self):
        x = row('id', 'Sample', 'a', 'b')
        observed = list(set(x['ingredients']) - {hidden(x, 19)})
        self.assertTrue(predict(x, [], observed, 19)['unseen'])
        self.assertFalse(predict(x, [], observed, 19)['popular_hit'])


if __name__ == '__main__':
    unittest.main()
