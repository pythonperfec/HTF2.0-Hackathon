import asyncio
import json
import logging
import os
import re
import time
from itertools import zip_longest
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urldefrag, urlencode, urljoin, urlparse, urlunparse

import httpx
from selectolax.lexbor import LexborHTMLParser

log = logging.getLogger('agent-search')
CACHE_PATH = Path('.cache/search.json')
TTL_SECONDS = 7 * 24 * 60 * 60
ROLE_TOPICS = {'finance': 'pricing billing cost', 'engineering': 'limits quotas memory runtime',
               'security': 'security isolation encryption'}
VENDOR_DOMAINS = {
    'aws': ['aws.amazon.com'], 'amazon': ['aws.amazon.com'], 'google cloud': ['cloud.google.com'],
    'cloudflare': ['cloudflare.com'], 'azure': ['azure.microsoft.com', 'learn.microsoft.com'],
    'go': ['go.dev', 'golang.org'], 'golang': ['go.dev', 'golang.org'], 'ruby': ['ruby-lang.org'],
    'sqlite': ['sqlite.org'], 'django': ['djangoproject.com', 'docs.djangoproject.com'],
    'postgresql': ['postgresql.org'], 'postgres': ['postgresql.org'],
}
ORG_DOMAINS = {
    'ietf': ['ietf.org', 'datatracker.ietf.org'], 'iana': ['iana.org'], 'rfc-editor': ['rfc-editor.org'],
    'w3c': ['w3.org'], 'unicode': ['unicode.org'], 'nist': ['nist.gov'], 'fda': ['fda.gov'],
    'cdc': ['cdc.gov'], 'epa': ['epa.gov'], 'irs': ['irs.gov'], 'nasa': ['nasa.gov'],
    'noaa': ['noaa.gov'], 'world health organization': ['who.int'], 'imf': ['imf.org'],
    'world bank': ['worldbank.org'], 'oecd': ['oecd.org'], 'eurostat': ['ec.europa.eu'],
    'nobel prize': ['nobelprize.org'], 'fifa': ['fifa.com'], 'ieee': ['ieee.org'],
    'kubernetes': ['kubernetes.io'], 'mozilla': ['mozilla.org', 'developer.mozilla.org'],
    'mdn': ['developer.mozilla.org'], 'apache': ['apache.org'], 'gnu': ['gnu.org'],
    'typescript': ['typescriptlang.org'], 'nodejs': ['nodejs.org'], 'node.js': ['nodejs.org'],
    'rust-lang': ['rust-lang.org'], 'python software foundation': ['python.org'],
    'python': ['python.org', 'docs.python.org'],
}
TRACKING_PARAMS = frozenset({
    'fbclid', 'gclid', 'gbraid', 'wbraid', 'dclid', 'msclkid', 'yclid', 'mc_cid', 'mc_eid',
    'ref', 'ref_src', 'ref_url', 'si', 'spm', 'ved', 'ei', 'mkt_tok', '_hsenc', '_hsmi',
    'igshid', 'twclid', 'srsltid', 'pk_campaign', 'pk_kwd', 'pk_source',
})
LANG_QUERY_PARAMS = frozenset({'lang', 'hl', 'locale'})
KNOWN_LANG_CODES = frozenset({
    'en', 'fr', 'de', 'es', 'it', 'pt', 'nl', 'pl', 'sv', 'no', 'da', 'fi', 'ru', 'zh',
    'ja', 'ko', 'ar', 'hi', 'tr', 'el', 'he', 'cs', 'hu', 'ro', 'ca', 'uk', 'vi', 'th', 'id',
    'en-us', 'en-gb', 'fr-fr', 'fr-ca', 'de-de', 'es-es', 'es-mx', 'pt-br', 'pt-pt',
    'zh-cn', 'zh-tw', 'zh-hans', 'zh-hant',
})
EXPLICIT_DOMAIN_RE = re.compile(r'\b([a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:gov|edu|org|mil|int|io|dev|net|com|uk|ca|eu))\b', re.I)
FACT_QUERY = re.compile(r'olympic|world cup|medal|tournament|census|landmark|biograph|\bpeople\b|\bperson\b|nobel|award|namesake|birth year|\bborn\b|founded|opened|bridge|tower|museum|telescope|observatory|river|pyramid|statue', re.I)
INDIRECT_QUERY = re.compile(r'namesake|laureate|birth year|named after|\bwho (?:was|is|designed|founded|built)|architect who', re.I)
WIKIPEDIA_USER_AGENT = 'AltF4AgentSearch/1.0 (https://github.com/pythonperfec/HTF2.0-Hackathon/issues)'
WIKI_TIMEOUT = 2.0
GENERIC_WIKI_TITLES = frozenset({
    'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
    'september', 'october', 'november', 'december',
    'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday',
    'earth', 'world', 'europe', 'asia', 'africa', 'north america', 'south america',
    'oceania', 'antarctica', 'united states', 'united kingdom', 'france', 'germany',
    'china', 'japan', 'india', 'russia', 'canada', 'australia', 'brazil', 'italy',
    'spain', 'mexico', 'south korea', 'north korea', 'sweden', 'denmark', 'norway',
    'netherlands', 'switzerland', 'poland', 'greece', 'egypt', 'israel', 'turkey',
    'argentina', 'chile', 'colombia', 'indonesia', 'thailand', 'vietnam', 'philippines',
    'pakistan', 'bangladesh', 'nigeria', 'south africa', 'kenya', 'ukraine', 'portugal',
    'belgium', 'austria', 'finland', 'ireland', 'new zealand', 'singapore', 'malaysia',
    'iran', 'iraq', 'saudi arabia', 'czech republic', 'czechia', 'hungary', 'romania',
    'england', 'scotland', 'wales', 'georgia',
})


def is_generic_wiki_title(title, query=''):
    raw = (title or '').strip()
    if not raw:
        return True
    if raw.lower().endswith('(disambiguation)'):
        return True
    base = re.sub(r'\s*\([^)]*\)\s*$', '', raw).strip().lower()
    normalized_query = re.sub(r'[^a-z0-9 ]+', ' ', (query or '').lower()).strip()
    if base == normalized_query:
        return False
    if base in GENERIC_WIKI_TITLES:
        return True
    if re.fullmatch(r'\d{1,4}s?', base) or re.fullmatch(r'\d+(?:st|nd|rd|th) century', base):
        return True
    return False
JUNK_EXTENSIONS = {'.xlsx', '.xls', '.docx', '.pptx', '.odt', '.ods', '.odp', '.zip', '.7z', '.rar', '.tar', '.gz',
                   '.bin', '.exe', '.dll', '.dmg', '.iso', '.apk', '.png', '.jpg', '.jpeg', '.gif', '.webp',
                   '.tif', '.tiff', '.heic', '.mp4', '.mov', '.avi', '.mp3', '.wav', '.m4a'}
DROP_DOMAINS = ('youtube.com', 'facebook.com', 'instagram.com', 'tiktok.com', 'x.com', 'pinterest.com', 'sporcle.com')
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
        domains = _vendor_domains(query)
        return [(query, domains), (f'{product} {topic}', domains)]
    vendor_domains = _vendor_domains(query)
    for pattern, domains, suffix in INTENTS:
        if re.search(pattern, query, re.I):
            return [(query, vendor_domains), (query + suffix, domains or vendor_domains)]
    if vendor_domains:
        return [(query, vendor_domains), (query + ' official documentation', vendor_domains)]
    return [(query, []), (f'{query} official documentation', [])]


def _vendor_domains(query):
    lowered = query.lower()
    tech_query = bool(re.search(r'\b(?:programming|language|runtime|compiler|docs|documentation|api|sdk|version|release|lts|library|package|module|memory|concurrency|syntax|stdlib|database|sql|framework)\b', lowered))
    found = []
    for name, domains in VENDOR_DOMAINS.items():
        if name == 'go' and not tech_query:
            continue
        if re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', lowered):
            found.extend(domains)
    return list(dict.fromkeys(found))


def _org_domains(query):
    lowered = query.lower()
    found = list(_vendor_domains(query))
    for name, domains in ORG_DOMAINS.items():
        if re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', lowered):
            found.extend(domains)
    for domain in EXPLICIT_DOMAIN_RE.findall(lowered):
        found.append(domain.removeprefix('www.'))
    return list(dict.fromkeys(found))


def _host_matches_domains(url, domains):
    host = (urlparse(url).hostname or '').lower().removeprefix('www.')
    return any(host == d or host.endswith('.' + d) for d in domains)


def _strip_tracking_query(query_string):
    if not query_string:
        return ''
    kept = [
        (k, v) for k, v in parse_qsl(query_string, keep_blank_values=True)
        if not k.lower().startswith('utm_') and k.lower() not in TRACKING_PARAMS
    ]
    return urlencode(kept, doseq=True)


def _language_dedupe_key(url):
    parsed = urlparse(url)
    host = re.sub(r'^(?:www\d*|a\d+|tip)\.', '', (parsed.hostname or '').lower())
    lang = ''
    if host.endswith('.wikipedia.org'):
        sub = host.split('.', 1)[0].replace('_', '-')
        if sub in KNOWN_LANG_CODES:
            lang = sub
            host = 'wikipedia.org'
    parts = [part for part in parsed.path.split('/') if part and part.lower() != 'draft']
    if not lang and parts and parts[0].lower().replace('_', '-') in KNOWN_LANG_CODES:
        lang = parts[0].lower().replace('_', '-')
        parts = parts[1:]
    # Strip trailing .html/.htm/.md and empty query values for near-duplicate detection.
    if parts:
        parts[-1] = re.sub(r'\.(?:html?|md)$', '', parts[-1], flags=re.I)
    query_pairs = [(k, v) for k, v in parse_qsl(_strip_tracking_query(parsed.query), keep_blank_values=False)]
    kept_pairs = []
    for k, v in query_pairs:
        if k.lower() in LANG_QUERY_PARAMS and v.lower() in KNOWN_LANG_CODES:
            lang = lang or v.lower()
        else:
            kept_pairs.append((k, v))
    path = '/' + '/'.join(parts) if parts else '/'
    return lang, (host, path, urlencode(sorted(kept_pairs), doseq=True))


def clean_candidate_url(url):
    if not isinstance(url, str): return None
    url, _ = urldefrag(url.strip())
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {'http', 'https'} or not parsed.hostname or any(ch.isspace() for ch in url):
        return None
    if parsed.hostname.lower() in {'www.sec.gov', 'sec.gov'} and parsed.path.rstrip('/').lower() == '/ix':
        docs = parse_qs(parsed.query).get('doc', [])
        document = unquote(docs[0]) if docs else ''
        if not document.startswith('/Archives/') or '..' in document.split('/') or '\\' in document:
            return None
        url = 'https://www.sec.gov' + document
        parsed = urlparse(url)
    if Path(parsed.path).suffix.lower() in JUNK_EXTENSIONS:
        return None
    host = (parsed.hostname or '').lower()
    if any(host == domain or host.endswith('.' + domain) for domain in DROP_DOMAINS):
        return None
    if host.endswith('wikipedia.org'):
        match = re.match(r'^/api/rest_v1/page/(?:html|summary)/(.+)$', parsed.path, re.I)
        if match:
            url = urlunparse((parsed.scheme, parsed.netloc, '/wiki/' + match.group(1), parsed.query, '', ''))
            parsed = urlparse(url)
    path = parsed.path.lower()
    if re.search(r'/admin(?:/|$)', path) or re.search(r'/llms(?:-full)?\.txt$', path):
        return None
    if re.search(r'/search$', path) and re.search(r'(?:^|&)q=', parsed.query, re.I):
        return None
    if host.endswith('wikipedia.org'):
        if unquote(path).rstrip('/').endswith('_(disambiguation)'):
            return None
        if re.search(r'/wiki/(?:talk|user|user_talk|history):', path) or re.search(r'(?:^|/)wiki/(?:special:|talk:|user:)', path):
            return None
        params = parsed.query.lower()
        if 'oldid=' in params or 'action=raw' in params or 'action=history' in params:
            return None
        if path.endswith('/history') or '/history/' in path:
            return None
    if re.search(r'(?:^|&)format=json(?:&|$)', parsed.query, re.I):
        return None
    if host.startswith('api.') and re.search(r'/(?:api|v\d+(?:\.\d+)?)/', path):
        return None
    cleaned_path = parsed.path if host == 'web.archive.org' else re.sub(r'/{2,}', '/', parsed.path)
    cleaned_query = _strip_tracking_query(parsed.query)
    if cleaned_query != parsed.query or cleaned_path != parsed.path:
        url = urlunparse((parsed.scheme, parsed.netloc, cleaned_path, parsed.params, cleaned_query, ''))
    return url


def _site_copy_key(url):
    parsed=urlparse(url)
    host=re.sub(r'^www(?:2|3)?\.', '', (parsed.hostname or '').lower())
    parts=[part for part in parsed.path.split('/') if part and part.lower()!='draft']
    path='/'+'/'.join(parts) if parts else '/'
    return host,path,parsed.query


def _archive_target(url):
    parsed=urlparse(url)
    if parsed.hostname!='web.archive.org': return None
    match=re.match(r'^/web/\d{4,14}(?:[a-z_]+)?/(https?://.+)$',unquote(parsed.path),re.I)
    return clean_candidate_url(match.group(1)) if match else None


def _copy_penalty(url):
    parsed=urlparse(url)
    host=(parsed.hostname or '').lower()
    return int(host.startswith(('www2.','www3.'))) + int(bool(re.search(r'/draft(?:/|$)',parsed.path,re.I))) + int(host=='web.archive.org')


def select_candidates(items):
    candidates=[]
    for item in items:
        url=clean_candidate_url(item.get('url'))
        if url: candidates.append({**item,'url':url})
    live_keys={_site_copy_key(item['url']) for item in candidates if not _archive_target(item['url'])}
    candidates=[item for item in candidates if not (_archive_target(item['url']) and _site_copy_key(_archive_target(item['url'])) in live_keys)]
    grouped={}; order=[]
    for item in candidates:
        key=_site_copy_key(item['url'])
        if key not in grouped:
            grouped[key]=item; order.append(key); continue
        old=grouped[key]
        if _copy_penalty(item['url']) < _copy_penalty(old['url']):
            chosen={**old,**item}
        else:
            chosen={**item,**old}
        priorities=[value for value in (old.get('canonical_priority'),item.get('canonical_priority')) if value is not None]
        if priorities: chosen['canonical_priority']=min(priorities)
        chosen['targeted']=bool(old.get('targeted') or item.get('targeted'))
        grouped[key]=chosen
    # Deduplicate alternate-language copies, preferring English when present.
    lang_grouped={}; lang_order=[]
    for key in order:
        item=grouped[key]
        lang,lang_key=_language_dedupe_key(item['url'])
        if not lang:
            lang_grouped[key]=(lang,item); lang_order.append(key); continue
        if lang_key not in lang_grouped:
            lang_grouped[lang_key]=(lang,item); lang_order.append(lang_key); continue
        old_lang,old_item=lang_grouped[lang_key]
        prefer_new=(lang=='en' or lang.startswith('en-')) and not (old_lang=='en' or old_lang.startswith('en-'))
        chosen={**old_item,**item} if prefer_new else {**item,**old_item}
        chosen_lang=lang if prefer_new else old_lang
        priorities=[value for value in (old_item.get('canonical_priority'),item.get('canonical_priority')) if value is not None]
        if priorities: chosen['canonical_priority']=min(priorities)
        chosen['targeted']=bool(old_item.get('targeted') or item.get('targeted'))
        lang_grouped[lang_key]=(chosen_lang,chosen)
    return [lang_grouped[key][1] for key in lang_order]


async def wikipedia_search(query, client, limit=3):
    response = await client.get('https://en.wikipedia.org/w/api.php', headers={'User-Agent': WIKIPEDIA_USER_AGENT}, params={
        'action': 'query', 'list': 'search', 'srsearch': query, 'format': 'json', 'srlimit': limit,
    }, timeout=WIKI_TIMEOUT)
    response.raise_for_status()
    hits = response.json().get('query', {}).get('search', [])
    items = []
    for hit in hits[:limit]:
        title = hit.get('title') or ''
        if not title or is_generic_wiki_title(title, query): continue
        items.append({'url': 'https://en.wikipedia.org/wiki/' + quote(title.replace(' ', '_')),
                      'title': title, 'snippet': re.sub('<[^>]+>', ' ', hit.get('snippet', ''))})
    return items


def _answer_names(answer, query):
    query_words = {x.lower() for x in re.findall(r"[^\W\d_]+", query, re.UNICODE)}
    common = {'the', 'a', 'an', 'in', 'on', 'at', 'of', 'for', 'and', 'or', 'was', 'is', 'are', 'who', 'which', 'known', 'named', 'after', 'born', 'year', 'according', 'source'}
    tokens = re.finditer(r"[^\W\d_][^\W\d.'-]*", answer or '', re.UNICODE)
    names, group = [], []
    def flush():
        if not group:
            return
        name = ' '.join(group).strip()
        words = name.lower().split()
        if len(words) > 1 and not all(word in common or word in query_words for word in words) and name not in names:
            names.append(name)
        group.clear()
    for token in tokens:
        word = token.group(0)
        if word[0].isupper():
            group.append(word)
        else:
            flush()
    flush()
    return names[:3]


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


async def tavily(query, domains=None, client=None, include_answer=False):
    key = json.dumps(['v3', query, domains or [], include_answer])
    cached = _get(key)
    if cached is not None:
        log.info(json.dumps({'event': 'search_cache_hit', 'query': query}))
        return cached
    api_key = os.getenv('TAVILY_API_KEY')
    if not api_key:
        return []
    body = {'api_key': api_key, 'query': query[:390], 'search_depth': 'basic', 'max_results': 10,
            'include_answer': include_answer}
    if domains:
        body['include_domains'] = domains
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        response = await client.post('https://api.tavily.com/search', json=body, timeout=5)
        response.raise_for_status()
        data = response.json()
        items = [{**i, 'snippet': i.get('content') or ''} for i in data.get('results', [])[:10]]
        if include_answer and items:
            items[0]['_answer'] = data.get('answer') or ''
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
        return await asyncio.to_thread(parse_site, response.text, str(response.url))
    finally:
        if own:
            await client.aclose()


async def search(query, role=None, source=None, client=None):
    queries = plan(query, role)
    indirect = bool(INDIRECT_QUERY.search(query))
    if source and source.get('search_url'):
        if not role:
            queries = queries[:1]
        jobs = [site_search(source['search_url'], q, client) for q, _ in queries]
    else:
        jobs = [tavily(q, domains, client, include_answer=(indirect and index == 0)) for index, (q, domains) in enumerate(queries)]
    extra_jobs = []
    if client and FACT_QUERY.search(query):
        extra_jobs.append(asyncio.create_task(wikipedia_search(query, client, 3)))
    raw_groups = await asyncio.gather(*jobs, return_exceptions=True)
    groups = [g if isinstance(g, list) else [] for g in raw_groups]
    if not source:
        expected_domains = _org_domains(query)
        if expected_domains:
            present = any(
                item.get('url') and _host_matches_domains(item['url'], expected_domains)
                for group in groups for item in group
            )
            if not present:
                extra = await tavily(query, expected_domains, client)
                if isinstance(extra, list) and extra:
                    groups.append([{**item, 'targeted': True} for item in extra])
    if extra_jobs:
        done, pending = await asyncio.wait(extra_jobs, timeout=WIKI_TIMEOUT)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            try:
                result = task.result()
                if isinstance(result, list):
                    groups.append(result)
            except Exception:
                pass
    answer = ''
    if indirect and not source:
        answer = next((item.get('_answer', '') for group in groups for item in group if item.get('_answer')), '')
        names = _answer_names(answer, query)
        if client and names:
            name_tasks = {asyncio.create_task(wikipedia_search(name, client, 1)): name for name in names}
            done, pending = await asyncio.wait(name_tasks, timeout=WIKI_TIMEOUT)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for task, name in name_tasks.items():
                if task in done:
                    try:
                        group = task.result()
                        if isinstance(group, list):
                            groups.append([{**item, 'second_hop_name': name} for item in group])
                    except Exception:
                        pass
    if len(groups) > 1:
        groups[1] = [{**item, 'targeted': True} for item in groups[1]]
    rfc = re.search(r'\brfc\s?(\d{1,6})\b', query, re.I)
    citation = re.search(r'\b(\d{1,4})\s+U\.?\s?S\.?\s+(\d{1,4})\b', query, re.I)
    canonical = []
    if rfc:
        number = rfc.group(1)
        canonical = [
            {'url': f'https://www.rfc-editor.org/rfc/rfc{number}.html', 'title': f'RFC {number}', 'snippet': '', 'targeted': True, 'canonical_priority': 0},
            {'url': f'https://datatracker.ietf.org/doc/html/rfc{number}', 'title': f'RFC {number}', 'snippet': '', 'targeted': True, 'canonical_priority': 1},
        ]
    elif citation:
        volume, page = citation.groups()
        canonical = [
            {'url': f'https://supreme.justia.com/cases/federal/us/{volume}/{page}/', 'title': f'{volume} U.S. {page}', 'snippet': '', 'targeted': True, 'canonical_priority': 0},
            {'url': f'https://www.law.cornell.edu/supremecourt/text/{volume}/{page}', 'title': f'{volume} U.S. {page}', 'snippet': '', 'targeted': True, 'canonical_priority': 1},
        ]
    merged = {}
    # Keep canonical sources first; interleave the rest so targeted results are never cut off behind the first ten.
    for row in (canonical, *zip_longest(*groups)):
        for item in row:
            if item and item.get('url') and not item.get('_meta'):
                url = clean_candidate_url(item['url'])
                if not url: continue
                previous = merged.get(url)
                row = {k: v for k, v in item.items() if k != '_answer'}
                merged[url] = {**row, 'url': url, **(previous or {}),
                               'canonical_priority': min(x for x in (item.get('canonical_priority'), (previous or {}).get('canonical_priority')) if x is not None) if item.get('canonical_priority') is not None or (previous or {}).get('canonical_priority') is not None else None,
                               'targeted': bool(item.get('targeted') or (previous or {}).get('targeted')),
                               'second_hop_name': item.get('second_hop_name') or (previous or {}).get('second_hop_name')}
    return await asyncio.to_thread(select_candidates, list(merged.values()))
