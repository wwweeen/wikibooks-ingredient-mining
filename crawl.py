"""A narrowly scoped HTML crawler. No network calls happen on import."""
import argparse
import collections
import datetime as dt
import email.utils
import gzip
import hashlib
import io
import json
import re
import time
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from common import normalize, stable

HOST = 'en.wikibooks.org'
BASE = 'https://' + HOST
BOT = 'CookbookCourseResearchBot'
CATEGORIES = ('bread', 'cake', 'cookies', 'curry', 'fried rice', 'pasta', 'pizza', 'salad', 'soup', 'casserole')
CATEGORY_INDEX = BASE + '/wiki/Category:Recipes_by_type'
PLURALS = {'bread': 'breads', 'cake': 'cakes', 'cookies': 'cookie', 'curry': 'curries',
           'pizza': 'pizzas', 'salad': 'salads', 'soup': 'soups', 'casserole': 'casseroles'}
CAP = 2_000_000
VOID = set('area base br col embed hr img input link meta param source track wbr'.split())
HEAD = {'h' + str(i): i for i in range(1, 7)}
OMIT = re.compile(r'\b(?:optional|garnish(?:es)?|serving|substitutions?|toppings? \(optional\))\b', re.I)


class Node:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def nodes(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.nodes()

    def text(self, exclude=()):
        if self.tag in exclude or set(self.attrs.get('class', '').split()) & {'mw-editsection', 'reference', 'sortkey'}:
            return ''
        return ''.join(c.text(exclude) if isinstance(c, Node) else c for c in self.children)


class DOM(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = Node('root')
        self.stack = [self.root]
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def canonical(url, parent=BASE):
    try:
        u = urlsplit(urljoin(parent, url))
    except ValueError:
        return None
    if u.scheme != 'https' or u.netloc.lower() != HOST or u.query:
        return None
    path = unquote(u.path).replace(' ', '_')
    category = re.fullmatch(r'/wiki/Category:(?:Recipes_for_[^/]+|[^/]+_[Rr]ecipes|Recipes_by_type)', path)
    if not path.startswith('/wiki/Cookbook:') and not category and path != '/robots.txt':
        return None
    if any(p in ('..', '.') for p in path.split('/')):
        return None
    return BASE + quote(path, safe="/:'(),-_.!~")


def category_url(category):
    return canonical('/wiki/Category:Recipes_for_' + category.replace(' ', '_'))


def locate_categories(html):
    box = next((n for n in DOM(html).root.nodes() if n.attrs.get('id') == 'mw-subcategories'), None)
    paths = {}
    if box:
        for node in box.nodes():
            if node.tag == 'a' and node.attrs.get('href'):
                url = canonical(node.attrs['href'], CATEGORY_INDEX)
                if url and '/wiki/Category:' in url:
                    label = unquote(url.partition('Category:')[2]).replace('_', ' ').lower()
                    paths[label] = url
    found = {}
    for key in CATEGORIES:
        variants = (key,) + ((PLURALS[key],) if key in PLURALS else ())
        names = [pattern.format(v) for v in variants for pattern in ('recipes for {}', '{} recipes')]
        found[key] = next((paths[name] for name in names if name in paths), category_url(key))
    return found

def category_links(html, page_url):
    area = next((n for n in DOM(html).root.nodes() if n.attrs.get('id') == 'mw-pages'), None)
    if area is None:
        raise ValueError('Missing category page section #mw-pages')
    return {url for n in area.nodes() if n.tag == 'a' and n.attrs.get('href')
            for url in [canonical(n.attrs['href'], page_url)] if url and '/wiki/Cookbook:' in url}


def shorttext(node, exclude=()):
    return ' '.join(node.text(exclude).split())


def content_blocks(node):
    if node.tag in HEAD or node.tag in ('ul', 'ol', 'table'):
        yield node
        return
    if node.tag in ('script', 'style', 'figure', 'nav', 'aside'):
        return
    for child in node.children:
        if isinstance(child, Node):
            yield from content_blocks(child)


def list_lines(node, optional=False):
    for li in node.children:
        if not isinstance(li, Node) or li.tag != 'li':
            continue
        raw = shorttext(li, ('ul', 'ol', 'sup'))
        nested = [n for n in li.children if isinstance(n, Node) and n.tag in ('ul', 'ol')]
        if nested:
            for nested_list in nested:
                yield from list_lines(nested_list, optional or bool(OMIT.search(raw)))
        elif raw:
            yield raw, optional


def table_lines(node):
    column = None
    for row in (n for n in node.nodes() if n.tag == 'tr'):
        cells = [n for n in row.children if isinstance(n, Node) and n.tag in ('td', 'th')]
        texts = [shorttext(n, ('sup',)) for n in cells]
        headings = [i for i, text in enumerate(texts) if text.lower().strip(':') in ('ingredient', 'ingredients')]
        if headings:
            column = headings[0]
        elif column is not None and len(texts) > column and texts[column] and not all(c.tag == 'th' for c in cells):
            yield texts[column], False


def extract(html):
    dom = DOM(html).root
    title_node = next((n for n in dom.nodes() if n.attrs.get('id') == 'firstHeading'), None)
    area = next((n for n in dom.nodes() if 'mw-parser-output' in n.attrs.get('class', '').split()), None)
    title = re.sub(r'^Cookbook\s*:\s*', '', shorttext(title_node)) if title_node else ''
    if area is None or not title:
        return title, [], [], 'missing_content_or_title'
    active = optional = None
    lines = []
    found = False
    # The headings can be wrapped in MediaWiki's div.mw-heading or in section elements.
    for n in content_blocks(area):
        if n.tag in HEAD:
            depth = HEAD[n.tag]
            label = shorttext(n).lower().strip(' :')
            if active is not None and depth <= active:
                active = optional = None
            if label in ('ingredient', 'ingredients'):
                found, active, optional = True, depth, None
            elif active is not None:
                if optional is not None and depth <= optional:
                    optional = None
                if OMIT.search(label):
                    optional = depth
        elif active is not None:
            items = table_lines(n) if n.tag == 'table' else list_lines(n)
            for raw, is_optional in items:
                value, reason = (None, 'optional_section') if optional or is_optional else normalize(raw)
                lines.append({'raw': raw, 'ingredient': value, 'reason': reason})
    names = sorted({item['ingredient'] for item in lines if item['ingredient'] is not None})
    status = 'ok' if len(names) >= 2 else ('insufficient_ingredients' if found else 'missing_ingredients_heading')
    return title, names, lines, status


def dump(path, obj):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def jsonl(path, rows):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    temporary.replace(path)


class StopCrawl(RuntimeError):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


class ScopedRedirect(HTTPRedirectHandler):
    def __init__(self, client):
        self.client = client

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dst = canonical(newurl, req.full_url)
        if (dst is None or dst == BASE + '/robots.txt' or self.client.robots is None
                or code not in (301, 302, 303, 307, 308)):
            raise StopCrawl('Redirect outside the permitted scope: ' + newurl)
        self.client.check(dst)
        self.client.wait()
        return super().redirect_request(req, fp, code, msg, headers, dst)


class Fetcher:
    def __init__(self, cache, contact, delay):
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self.ua = '{}/1.0 ({})'.format(BOT, contact)
        self.delay = max(2.0, delay)
        self.last = None
        self.robots = None
        self.opener = build_opener(ScopedRedirect(self))
        self.hits = self.requests = 0

    def wait(self):
        if self.last is not None:
            time.sleep(max(0, self.last + self.delay - time.monotonic()))
        self.last = time.monotonic()
        self.requests += 1

    def check(self, url):
        if self.robots is None or not self.robots.can_fetch(BOT, url):
            raise StopCrawl('Disallowed by robots.txt: ' + url)

    def load_robots(self):
        html, _ = self.fetch(BASE + '/robots.txt', robots=True)
        self.robots = RobotFileParser(BASE + '/robots.txt')
        self.robots.parse(html.splitlines())
        self.delay = max(self.delay, self.robots.crawl_delay(BOT) or 0)
        rr = self.robots.request_rate(BOT)
        if rr and rr.requests:
            self.delay = max(self.delay, rr.seconds / rr.requests)

    def fetch(self, url, robots=False):
        if not robots:
            self.check(url)
        path = self.cache / (stable(url) + '.json')
        if not robots and path.is_file():
            entry = json.loads(path.read_text(encoding='utf-8'))
            self.check(entry['url'])
            self.hits += 1
            return entry['body'], entry
        for i in range(2):
            try:
                self.wait()
                req = Request(url, headers={'User-Agent': self.ua, 'Accept': 'text/plain' if robots else 'text/html', 'Accept-Encoding': 'gzip'})
                with self.opener.open(req, timeout=25) as response:
                    body = response.read(CAP + 1)
                    if len(body) > CAP:
                        raise StopCrawl('Response exceeds size cap: ' + url)
                    if response.headers.get('Content-Encoding', '').lower() == 'gzip':
                        with gzip.GzipFile(fileobj=io.BytesIO(body)) as decoded:
                            body = decoded.read(CAP + 1)
                        if len(body) > CAP:
                            raise StopCrawl('Decompressed response exceeds size cap: ' + url)
                    if not robots and response.headers.get_content_type() != 'text/html':
                        raise ValueError('Non-HTML response')
                    entry = {'url': canonical(response.geturl()), 'fetched_at': now(),
                             'body': body.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')}
                    dump(path, entry)
                    return entry['body'], entry
            except HTTPError as exc:
                retry = exc.headers.get('Retry-After')
                if exc.code == 429 or (exc.code == 503 and retry):
                    seconds = 60
                    if retry:
                        try:
                            seconds = int(retry)
                        except ValueError:
                            try:
                                seconds = (email.utils.parsedate_to_datetime(retry) - dt.datetime.now(dt.timezone.utc)).total_seconds()
                            except (ValueError, TypeError):
                                pass
                    if i == 0 and seconds <= 120:
                        time.sleep(max(seconds, self.delay))
                        continue
                    raise StopCrawl('HTTP {}; resume no earlier than Retry-After: {}'.format(exc.code, retry or '60s')) from exc
                if exc.code >= 500:
                    raise StopCrawl('Upstream unavailable (HTTP {}); retry later: {}'.format(exc.code, url)) from exc
                if exc.code in (401, 403) or robots:
                    raise StopCrawl('Access refused (HTTP {}): {}'.format(exc.code, url)) from exc
                raise
            except (HTTPException, EOFError, gzip.BadGzipFile, TimeoutError, ConnectionError) as exc:
                if i == 0:
                    time.sleep(max(self.delay, 10.0))
                    continue
                raise ValueError('Response transport failed twice: {} ({})'.format(url, type(exc).__name__)) from exc


def crawl(out, contact, mode, delay):
    client = Fetcher(out / 'cache', contact, delay)
    accepted, audit, categories = {}, [], {}
    run_error = None
    try:
        client.load_robots()
        chosen = collections.defaultdict(set)
        index, _ = client.fetch(CATEGORY_INDEX)
        for category, url in locate_categories(index).items():
            try:
                html, data = client.fetch(url)
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                categories[category] = {'url': url, 'listed': 0, 'selected': 0, 'status': 'category_not_found'}
                continue
            listed = sorted(category_links(html, data['url']), key=lambda url: (stable(category, url), url))
            if mode == 'pilot':
                selected = [u for u in listed if u not in chosen][:4]
            else:
                selected = listed[:70]
            categories[category] = {'url': data['url'], 'listed': len(listed), 'selected': len(selected)}
            for url in selected:
                chosen[url].add(category)
        if not chosen:
            raise StopCrawl('No recipes found within the allowed categories')
        consecutive_transport_errors = 0
        for url, labels in chosen.items():
            item = {'requested_url': url, 'categories': sorted(labels)}
            try:
                html, fetched = client.fetch(url)
                consecutive_transport_errors = 0
                title, names, lines, status = extract(html)
                item.update(url=fetched['url'], fetched_at=fetched['fetched_at'], title=title, lines=lines, status=status)
                if status == 'ok':
                    row = {'url': fetched['url'], 'title': title, 'categories': sorted(labels),
                           'fetched_at': fetched['fetched_at'], 'ingredients': names}
                    if row['url'] in accepted:
                        accepted[row['url']]['categories'] = sorted(set(accepted[row['url']]['categories']) | labels)
                        item['status'] = 'duplicate_redirect'
                    else:
                        accepted[row['url']] = row
            except StopCrawl as exc:
                item.update(status='crawl_stopped', error=str(exc))
                audit.append(item)
                raise
            except (HTTPError, ValueError, URLError, TimeoutError) as exc:
                item.update(status='fetch_or_parse_error', error=str(exc))
                if isinstance(exc, ValueError) and str(exc).startswith('Response transport failed twice'):
                    consecutive_transport_errors += 1
                if consecutive_transport_errors >= 3 or (isinstance(exc, (URLError, TimeoutError)) and not isinstance(exc, HTTPError)):
                    audit.append(item)
                    raise StopCrawl('Transport failure; resume after checking connectivity') from exc
            audit.append(item)
            print('{:>3} {:30} {}'.format(len(audit), item['status'], url), flush=True)
    except (StopCrawl, ValueError, URLError, TimeoutError) as exc:
        run_error = str(exc)
        raise
    except KeyboardInterrupt:
        run_error = 'Interrupted by operator'
        raise
    except Exception as exc:
        run_error = '{}: {}'.format(type(exc).__name__, exc)
        raise
    finally:
        recipe_file = out / (mode + '_recipes.jsonl')
        jsonl(recipe_file, sorted(accepted.values(), key=lambda row: row['url']))
        jsonl(out / (mode + '_audit.jsonl'), audit)
        dump(out / (mode + '_stats.json'), {'mode': mode, 'complete': run_error is None, 'error': run_error,
             'finished_at': now(), 'categories': categories, 'attempted': len(audit), 'accepted': len(accepted),
             'status_counts': dict(collections.Counter(x['status'] for x in audit)),
             'line_exclusions': dict(collections.Counter(line['reason'] for x in audit for line in x.get('lines', []) if line['reason'])),
             'distinct_ingredients': len({name for row in accepted.values() for name in row['ingredients']}),
             'requests': client.requests, 'cache_hits': client.hits,
             'recipes_sha256': hashlib.sha256(recipe_file.read_bytes()).hexdigest()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['pilot', 'full'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--contact', required=True, help='Real operator contact (mailto:address or HTTPS project contact page)')
    parser.add_argument('--delay', type=float, default=2.0)
    args = parser.parse_args()
    if (not re.fullmatch(r'(?:mailto:[^\s@]+@[^\s@]+\.[^\s@]+|https://[^\s]+)', args.contact)
            or any(x in args.contact.lower() for x in ('example.com', 'example.org', 'your-email'))):
        parser.error('Provide a real HTTPS or mailto contact, not a placeholder')
    if args.mode == 'full':
        pilot = args.out / 'pilot_stats.json'
        review = args.out / 'pilot_review.json'
        if not pilot.is_file() or not json.loads(pilot.read_text(encoding='utf-8')).get('complete') or not review.is_file():
            parser.error('Finish pilot and record the manual review in pilot_review.json before full crawl')
        record = json.loads(review.read_text(encoding='utf-8-sig'))
        if not record.get('approved') or len(record.get('checks', [])) < 10:
            parser.error('Pilot review needs approval and at least ten recorded checks')
    try:
        crawl(args.out, args.contact, args.mode, args.delay)
    except (StopCrawl, ValueError, URLError, TimeoutError) as exc:
        parser.exit(2, 'Crawl not complete: {}\n'.format(exc))


if __name__ == '__main__':
    main()
