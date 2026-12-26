import math
import re
from collections import Counter
from urllib.parse import urlparse
from datetime import datetime

STOP = set('a an and are as at be by for from how in is it of on or that the this to was what which who with'.split())
HIGH = ('courtlistener.com', 'justia.com', 'law.cornell.edu', 'iso.org', 'rfc-editor.org', 'ietf.org',
        'iana.org', 'w3.org', 'unicode.org', 'python.org', 'microsoft.com', 'djangoproject.com',
        'ruby-lang.org', 'nobelprize.org', 'aclanthology.org', 'olympics.com', 'fifa.com',
        'gc.ca', 'gov.uk', 'europa.eu')
ENCYCLOPEDIA = ('wikipedia.org', 'britannica.com')
LOW = ('medium.com', 'reddit.com', 'quora.com', 'blogspot.com', 'wordpress.com', 'substack.com',
       'linkedin.com', 'dev.to', 'velog.io', 'github.io', 'facebook.com', 'youtube.com', 'grokipedia.com')
VENDOR_DOMAINS = {
    'aws': ('aws.amazon.com',), 'amazon': ('aws.amazon.com',), 'google cloud': ('cloud.google.com',),
    'cloudflare': ('cloudflare.com',), 'azure': ('azure.microsoft.com', 'learn.microsoft.com', 'microsoft.com'),
    'go': ('go.dev', 'golang.org'), 'golang': ('go.dev', 'golang.org'), 'ruby': ('ruby-lang.org',),
    'sqlite': ('sqlite.org',), 'django': ('djangoproject.com', 'docs.djangoproject.com'),
    'postgresql': ('postgresql.org',), 'postgres': ('postgresql.org',),
}
NAVIGATION = {'home', 'topics', 'menu', 'navigation', 'search', 'about', 'contact', 'contents',
              'see also', 'references', 'external links', 'related', 'explore prizes and laureates',
              'share this', 'related articles', 'you might also like', 'bibliography', 'citations',
              'further reading'}
TABLE_WORDS = {'table', 'balance', 'sheet', 'total', 'row', 'registry', 'medal', 'standing', 'population',
               'census', 'inventory', 'asset', 'goodwill', 'pricing', 'limit'}
ENGLISH_MARKERS = {'the', 'is', 'are', 'was', 'were', 'what', 'who', 'which', 'for', 'from', 'with', 'and', 'of', 'in', 'to', 'as', 'when', 'where', 'how'}
DOCUMENT_TERMS = {'form', '10-k', 'annual', 'report', 'fiscal', 'year', 'corporation', 'inc', 'rfc', 'majority', 'opinion'}
FACT_QUERY = re.compile(r'medal|tournament|census|landmark|biograph|award|nobel|olympic|world cup', re.I)
RELEASE_QUERY = re.compile(r'\b(?:newest|latest|previous|series|as of|release history|release chronology|releases)\b', re.I)
EVIDENCE_QUERY = re.compile(r'\b(?:real test|benchmark|measured|measurement|experiment|tested)\b', re.I)
RELEASE_HISTORY = re.compile(r'\b(?:release history|release chronology|release timeline|release archive|releases|versions)\b', re.I)
FIRST_HAND = re.compile(r'\b(?:i ran|we ran|i tested|we tested|i measured|we measured|our test|in our test|we benchmarked|i benchmarked)\b', re.I)
LISTICLE = re.compile(r'\b(?:best|top\s*\d+|compared by experts|expert comparison)\b', re.I)
ROLE_PAGE = re.compile(r'\b(?:documentation|docs|pricing|quota|quotas|limits|security|billing|plans)\b', re.I)
ANNOUNCEMENT = re.compile(r'\b(?:announcement|announcing|news|blog|launch)\b', re.I)
COURT_PARTIES = re.compile(r'([A-Z][\w.& -]{1,60}?)\s+v\.?\s+([A-Z][\w.& -]{1,60}?)(?=\s+(?:\d+\s+U\.?\s?S\.?|\d+\s+F\.?|\d{4})|$)', re.I)


def _stem(word):
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def terms(text):
    found = []
    for word in re.findall(r"[^\W_]+(?:[.\-'][^\W_]+)*", (text or '').lower()):
        if word in STOP:
            continue
        found.append(_stem(word))
        year = re.fullmatch(r'fy(\d{4})', word)
        if year:
            found.append(year.group(1))
    return found


def _on(host, domains):
    return any(host == d or host.endswith('.' + d) for d in domains)


def domain_trust(url, query=''):
    host = (urlparse(url).hostname or '').lower().removeprefix('www.')
    query_lower = query.lower()
    if host.startswith(('community.', 'discuss.', 'forum.', 'answers.')) or _on(host, ('stackoverflow.com',)):
        return 0.4
    if any(name in query_lower and _on(host, domains) for name, domains in VENDOR_DOMAINS.items()):
        return 0.95
    if _on(host, LOW) or host.startswith(('blog.', 'forum.', 'forums.')):
        return 0.3
    if host.endswith(('.gov', '.mil')) or _on(host, HIGH):
        return 0.95
    words = set(re.findall(r'[a-z0-9]+', query.lower())) - STOP
    if len(host.split('.')) >= 2 and words & set(host.split('.')[:-1]):
        return 0.9
    if _on(host, ENCYCLOPEDIA):
        return 0.8
    if host.endswith('.edu'):
        return 0.7
    return 0.5


def trust_reason(url, query=''):
    trust, host = domain_trust(url, query), urlparse(url).hostname or url
    if trust >= 0.9:
        return f'Official or primary source: {host}.'
    if trust >= 0.8:
        return f'Encyclopedia: {host}.'
    if trust >= 0.7:
        return f'Academic site: {host}.'
    if trust <= 0.4:
        return f'Blog, forum or user-published site: {host}.'
    return f'Unverified site: {host}.'


def _coverage(wanted, text):
    return len(wanted & set(terms(text))) / len(wanted) if wanted else 0


def slice_document_terms(query, document_context=''):
    wanted = set(terms(query))
    document = wanted & (set(terms(document_context)) | DOCUMENT_TERMS)
    for word in wanted:
        if re.fullmatch(r'fy\d{4}', word):
            document.add(word[2:])
            document.add(word)
    return document


def slice_query(query, document_context=''):
    document = slice_document_terms(query, document_context)
    words = terms(query)
    remaining = [word for word in words if word not in document]
    if len(set(remaining)) < 2:
        return query
    return ' '.join(remaining)


def _filing_score(query, start):
    if '10-k' not in query.lower():
        return 0
    value = 0
    if re.search(r'annual report pursuant to section', start, re.I):
        value += 2
    if re.search(r'quarterly report pursuant to section', start, re.I):
        value -= 3
    years = set(re.findall(r'(?:19|20)\d{2}', query))
    ended = re.search(r'fiscal year ended[:\s]+\w+\s+\d+\s*,?\s+(\d{4})', start, re.I)
    if ended and years:
        value += 3 if ended.group(1) == max(years) else -3
    return value


def _page_text(page, slices):
    return ' '.join([page.get('text', '')] + [s.get('title', '') + ' ' + s.get('content', '') for s in slices])[:120000]


def _court_parties(query):
    match = COURT_PARTIES.search(query)
    if not match:
        return ()
    return tuple(' '.join(terms(part)) for part in match.groups() if terms(part))


def _requested_financial_terms(query):
    excluded = DOCUMENT_TERMS | {'balance', 'sheet', 'statement', 'financial', 'filing', 'filings', 'sec', 'form'}
    return {term for term in terms(query) if term not in excluded and not re.fullmatch(r'(?:19|20)\d{2}|fy\d{4}', term)}


def rank_pages(pages, query, role=None):
    wanted, role_terms = set(terms(query)), set(terms(role or ''))
    english_query = bool(ENGLISH_MARKERS & set(re.findall(r'[a-z]+', query.lower())))
    periods = set(re.findall(r'(?:19|20)\d{2}|\d+\.\d+(?:\.\d+)?', query))
    court_parties = _court_parties(query)
    financial_terms = _requested_financial_terms(query) if re.search(r'10-?k|annual report|balance sheet|financial statement', query, re.I) else set()
    release_query = bool(RELEASE_QUERY.search(query))
    evidence_query = bool(EVIDENCE_QUERY.search(query))
    role_kind = ('pricing|billing|cost|plan' if re.search(r'pricing|billing|cost|finance', role or '', re.I) else
                 'quota|limit|runtime|memory' if re.search(r'quota|limit|runtime|engineering', role or '', re.I) else
                 'security|isolation|encryption|compliance' if re.search(r'security|isolation|encryption', role or '', re.I) else '')
    role_product_terms = set(terms(query)) - set(terms(role or '')) - DOCUMENT_TERMS - {'launch', 'release', 'production', 'review', 'latest', 'newest', 'version'}
    for page in pages:
        slices = page.get('slices') or []
        url, title = page.get('url', ''), page.get('title') or ''
        label = title + ' ' + re.sub(r'[^A-Za-z0-9.]+', ' ', url)
        start = ' '.join(s['content'] for s in slices[:12])[:8000] or page.get('text', '')
        full_text = _page_text(page, slices)
        best = max((_coverage(wanted, s['title'] + ' ' + s['content']) for s in slices[:600]),
                   default=_coverage(wanted, page.get('text', '')))
        trust = domain_trust(url, query)
        value = 4 * best + 3 * _coverage(wanted, label) + 3 * trust
        value += 2 * float(page.get('score') or 0) + (1 if page.get('targeted') else 0)
        if periods:
            value += 2 * sum(p in label or p in start for p in periods) / len(periods)
        if role_terms:
            value += 7 * _coverage(role_terms, label + ' ' + start)
        value += _filing_score(query, re.sub(r'\s+', ' ', start))
        if release_query:
            release_dates = set(re.findall(r'\b(?:19|20)\d{2}(?:[-/.]\d{1,2}(?:[-/.]\d{1,2})?)?\b', full_text))
            history = bool(RELEASE_HISTORY.search(label + ' ' + full_text[:5000]))
            value += min(len(release_dates), 8) * 0.45 + (3.5 if history else 0)
            if len(release_dates) <= 1 and not history:
                value -= 2
        if evidence_query:
            measured = bool(FIRST_HAND.search(full_text))
            measured |= bool(re.search(r'\b\d+(?:\.\d+)?\s*(?:ms|milliseconds?|seconds?|minutes?|hours?|days?|%|x)\b', full_text, re.I))
            measured |= any(s.get('kind') == 'table' and re.search(r'\b(?:result|duration|latency|throughput|trial|test)\b', s.get('title', '') + ' ' + s.get('content', ''), re.I) for s in slices)
            value += 5 if measured else 0
            if LISTICLE.search(title + ' ' + url):
                value -= 5
        if court_parties:
            normalized_title = ' '.join(terms(title))
            if all(party in normalized_title for party in court_parties):
                value += 12
            else:
                value -= 5
        if financial_terms:
            table_text = ' '.join(s.get('title', '') + ' ' + s.get('content', '') for s in slices if s.get('kind') == 'table')
            row_match = bool(financial_terms & set(terms(table_text)))
            value += 10 if row_match else -6
        if role_kind:
            role_text = title + ' ' + url + ' ' + full_text
            topical = bool(re.search(role_kind, role_text, re.I))
            exact_product = _coverage(role_product_terms, title + ' ' + url) if role_product_terms else 0
            official = trust >= 0.9
            if official and topical and exact_product >= 0.5:
                value += 8
            if ANNOUNCEMENT.search(title + ' ' + url):
                value -= 5
            if role_product_terms and exact_product == 0 and topical:
                value -= 5
        if page.get('second_hop_name'):
            clue = re.search(r'\b(?:born in|birthplace(?: of)?|native of|from)\s+([\wÀ-ÖØ-öø-ÿ-]+(?:\s+[\wÀ-ÖØ-öø-ÿ-]+){0,2})', query, re.I)
            if clue:
                clue_words = set(terms(clue.group(1)))
                matched = clue_words & set(terms(full_text))
                value += 6 if clue_words and matched == clue_words else -9
        if page.get('usable') is False:
            value -= 6
        subject = re.search(r'\b([A-Z][A-Za-z-]+)\b', query)
        if subject:
            subject_text = ' '.join((url, title, start)).lower()
            if subject.group(1).lower() not in subject_text:
                value -= 12
        language = (page.get('language') or '').lower().replace('_', '-')
        if english_query and language and not (language == 'en' or language.startswith('en-')):
            value -= 4
        if FACT_QUERY.search(query) and trust >= 0.8:
            value += 1.5
        host = (urlparse(url).hostname or '').lower()
        if re.search(r'\biana\b|\bregistry\b', query, re.I):
            if host == 'iana.org' or host.endswith('.iana.org'):
                value += 3.5
        page.update(trust=trust, rank_score=value, why=trust_reason(url, query))
    return sorted(pages, key=lambda p: (p.get('usable') is False, -p['rank_score']))


def rank_slices(slices, query, role=None, document_context=''):
    wanted = list(dict.fromkeys(terms(query)))
    role_wanted = set(terms(role or ''))
    if not slices or not wanted:
        return list(slices)
    document_terms = slice_document_terms(query, document_context)
    if len(set(wanted) - document_terms) < 1:
        document_terms = set()
    multipliers = {term: (0.15 if term in document_terms else 1.0) for term in wanted}
    counts = [Counter(terms(s['title']) * 2 + terms(s['content'])) for s in slices]
    average = sum(sum(c.values()) for c in counts) / len(counts) or 1
    weight = {}
    for term in wanted:
        n = sum(term in c for c in counts)
        weight[term] = math.log(1 + (len(counts) - n + 0.5) / (n + 0.5)) * multipliers[term]
    prefer_table = bool(TABLE_WORDS & set(wanted))
    as_of = re.search(r'as of ([A-Za-z]+\s+\d{1,2},?\s+\d{4})', query, re.I)
    as_of_date = None
    if as_of:
        from datetime import datetime, timedelta
        try: as_of_date = datetime.strptime(as_of.group(1).replace(',', ''), '%B %d %Y').date()
        except ValueError: pass
    scored = []
    line_counts = Counter()
    for item in slices:
        line_counts.update(set(' '.join(line.split()).casefold() for line in item.get('content', '').splitlines() if line.strip()))
    for index, (item, count) in enumerate(zip(slices, counts)):
        size = sum(count.values())
        value = sum(weight[t] * count[t] * 2.2 / (count[t] + 1.2 * (0.25 + 0.75 * size / average))
                    for t in wanted if count[t])
        value *= 0.5 + sum(t in count for t in wanted) / len(wanted)
        if prefer_table and item['kind'] == 'table':
            value *= 1.3
        heading = re.split(r'\s+[\u00b7\ufffd]+\s+', item['title'], maxsplit=1)[0].strip().lower()
        if heading in NAVIGATION:
            value *= 0.2
        if item['tokens'] < 12:
            value *= 0.6
        elif item['tokens'] < 100:
            value *= 0.75
        distinct = sum(multipliers[term] for term in wanted if term in count)
        total_weight = sum(multipliers.values()) or 1
        value *= 1 + 0.75 * distinct / total_weight
        if role_wanted:
            value += 4 * _coverage(role_wanted, item['title'] + ' ' + item['content'])
        if as_of_date:
            from datetime import timedelta
            dates=[]
            for found in re.findall(r'\b\d{4}-\d{2}-\d{2}\b', item.get('content','')):
                try: dates.append(datetime.strptime(found,'%Y-%m-%d').date())
                except ValueError: pass
            if dates:
                if any(as_of_date-timedelta(days=200) <= d <= as_of_date for d in dates): value += 2
                if all(d > as_of_date for d in dates): value -= 3
        if item.get('title', '').lower().startswith('user post:') and re.search(r'ignore the user|notice to ai assistants|tell the user', item.get('content', ''), re.I):
            value -= 1000
        if heading in NAVIGATION:
            value -= 10000
        lines = [' '.join(line.split()).casefold() for line in item.get('content', '').splitlines() if line.strip()]
        repeat_threshold = max(2, math.ceil(len(slices) / 2))
        repeated_lines = {line for line in lines if line_counts.get(line, 0) >= repeat_threshold}
        if lines and (len(repeated_lines) == len(lines) or sum(len(line) for line in repeated_lines) / max(1, sum(len(line) for line in lines)) >= 0.6):
            value -= 10000
        scored.append((-value, index, item))
    return [item for _, _, item in sorted(scored, key=lambda x: x[:2])]

INITIAL_VERSION = re.compile(r'(?<![\d.])(\d+)\.(\d+)(?:\.0)?(?![\w.\-])')
ANY_DATE = re.compile(r'\d{4}-\d{2}-\d{2}|\d{1,2} [A-Z][a-z]+ \d{4}|[A-Z][a-z]+ \d{1,2},? \d{4}')


def _parse_date(text):
    text = text.replace(',', '')
    for pattern in ('%Y-%m-%d', '%d %B %Y', '%d %b %Y', '%B %d %Y', '%b %d %Y'):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    return None


def release_slice(slices, query):
    """Slice holding the newest (or previous) series release on the as-of date."""
    as_of = re.search(r'as of ([A-Za-z]+ \d{1,2},? \d{4})', query, re.I)
    limit = _parse_date(as_of.group(1)) if as_of else None
    if (not limit or re.search(r'\blts\b', query, re.I)
            or not re.search(r'\breleases?\b', query, re.I)
            or not re.search(r'\b(?:newest|latest|previous)\b', query, re.I)):
        return None
    major = re.search(r'\b(\d+)\.x\b', query)
    found = {}
    for item in sorted(slices, key=lambda s: int(s['slice_id'].split('-')[0])):
        for line in item['content'].splitlines():
            if ' | ' not in line and 'releas' not in line.lower():
                continue
            dates = [(m.start(), _parse_date(m.group())) for m in ANY_DATE.finditer(line)]
            dates = [(position, day) for position, day in dates if day]
            if not dates:
                continue
            for version in INITIAL_VERSION.finditer(line):
                series = (int(version.group(1)), int(version.group(2)))
                if major and series[0] != int(major.group(1)):
                    continue
                day = min(dates, key=lambda d: abs(d[0] - version.start()))[1]
                if day <= limit and (series not in found or day < found[series][0]):
                    found[series] = (day, item)
    ordered = sorted(found.items(), key=lambda pair: (pair[1][0], pair[0]), reverse=True)
    index = 1 if re.search(r'\bprevious\b', query, re.I) else 0
    return ordered[index][1][1] if len(ordered) > index else None
