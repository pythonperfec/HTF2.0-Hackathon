import asyncio
import json
import logging
import os
import re
import time
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser

log = logging.getLogger('agent-search')
CACHE_PATH = Path('.cache/search.json')
TTL_SECONDS = 7 * 24 * 60 * 60
ROLE_TOPICS = {'finance': 'pricing billing cost', 'engineering': 'limits quotas memory runtime',
               'security': 'security isolation encryption'}
GENERIC = {'review', 'launch', 'production', 'paid', 'plan', 'the', 'a', 'an', 'for', 'of', 'and'}
INTENTS = (
    (r'\b\d+\s+(?:U\.\s?S\.|F\.\s?[23]d|F\.\s?4th|S\.\s?Ct\.)|\bv\.\s',
     ['law.cornell.edu', 'supreme.justia.com', 'law.justia.com', 'courtlistener.com'], ''),
    (r'10-?k\b|annual report|balance sheet|financial position', ['sec.gov'], ''),
    (r'\brfc\s?\d+|\biana\b', ['rfc-editor.org', 'datatracker.ietf.org', 'iana.org'], ''),
    (r'\bpython\b.*(?:proposal|accepted|pep)|\bpep\s?\d+', ['peps.python.org', 'docs.python.org'], ''),
    (r'\bacl\b.*proceedings', ['aclanthology.org'], ''),
    (r'\brelease|\blts\b|\bversion|\bchangelog', [], ' official release notes'),
    (r'olympic|world cup|medal|census|nobel|biograph|\bborn\b|\bbirth|namesake|founded|opened|bridge|tower'
     r'|museum|telescope|observatory|river|pyramid|statue', ['en.wikipedia.org', 'nobelprize.org'], ''),
)


def _get(key):
    try:
        value = json.loads(CACHE_PATH.read_text(encoding='utf-8')).get(key)
        return value['items'] if value and time.time() - value['time'] < TTL_SECONDS else None
    except (OSError, ValueError, KeyError):
        return None


def _put(key, items):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(CACHE_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    data[key] = {'time': time.time(), 'items': items}
    CACHE_PATH.write_text(json.dumps(data), encoding='utf-8')


def plan(query, role=None):
    """Return (query, domains) pairs: the original first, then a targeted one."""
    if role:
        topic = ROLE_TOPICS.get(role.lower(), role)
        product = ' '.join(w for w in query.split() if w.lower() not in GENERIC) or query
        return [(query, []), (f'{product} {topic}', [])]
    for pattern, domains, suffix in INTENTS:
        if re.search(pattern, query, re.I):
            return [(query, []), (query + suffix, domains)]
    return [(query, []), (f'{query} official documentation', [])]


def parse_site(html, base):
    items = []
    for li in LexborHTMLParser(html).css('ol li'):
        link = li.css_first('a[href]')
        if not link:
            continue
        when, snippet = li.css_first('time[datetime]'), li.css_first('p')
        items.append({'url': urljoin(base, link.attributes['href']), 'title': link.text(strip=True),
                      'date': (when.attributes.get('datetime') or '')[:10] or None if when else None,
                      'snippet': snippet.text(strip=True) if snippet else ''})
    return items


async def tavily(query, domains=None, client=None):
    key = json.dumps(['v2', query, domains or []])
    cached = _get(key)
    if cached is not None:
        log.info(json.dumps({'event': 'search_cache_hit', 'query': query}))
        return cached
    api_key = os.getenv('TAVILY_API_KEY')
    if not api_key:
        return []
    body = {'api_key': api_key, 'query': query[:390], 'search_depth': 'basic', 'max_results': 10,
            'include_answer': False}
    if domains:
        body['include_domains'] = domains
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        response = await client.post('https://api.tavily.com/search', json=body, timeout=5)
        response.raise_for_status()
        items = [{**i, 'snippet': i.get('content') or ''} for i in response.json().get('results', [])[:10]]
        if items:
            _put(key, items)
        return items
    except Exception as error:
        log.warning(json.dumps({'event': 'search_failed', 'error': type(error).__name__}))
        return []
    finally:
        if own:
            await client.aclose()


async def site_search(base, query, client=None):
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        response = await client.get(base, params={'q': query}, timeout=5)
        response.raise_for_status()
        if 'json' in response.headers.get('content-type', ''):
            data = response.json()
            return data if isinstance(data, list) else data.get('results', [])
        return parse_site(response.text, str(response.url))
    finally:
        if own:
            await client.aclose()


async def search(query, role=None, source=None, client=None):
    queries = plan(query, role)
    if source and source.get('search_url'):
        if not role:
            queries = queries[:1]
        jobs = [site_search(source['search_url'], q, client) for q, _ in queries]
    else:
        jobs = [tavily(q, domains, client) for q, domains in queries]
    groups = [g if isinstance(g, list) else [] for g in await asyncio.gather(*jobs, return_exceptions=True)]
    if len(groups) > 1:
        groups[1] = [{**item, 'targeted': True} for item in groups[1]]
    rfc = re.search(r'\brfc\s?(\d{3,5})\b', query, re.I)
    if rfc and not source:
        groups.insert(0, [{'url': f'https://www.rfc-editor.org/rfc/rfc{rfc.group(1)}.html',
                           'title': f'RFC {rfc.group(1)}', 'snippet': '', 'targeted': True}])
    merged = {}
    # Interleave so targeted results are never cut off behind the first ten.
    for row in zip_longest(*groups):
        for item in row:
            if item and item.get('url'):
                previous = merged.get(item['url'])
                merged[item['url']] = {**item, **(previous or {}),
                                       'targeted': bool(item.get('targeted') or (previous or {}).get('targeted'))}
    return list(merged.values())