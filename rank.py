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
LOW = (
    'medium.com', 'reddit.com', 'quora.com', 'blogspot.com', 'wordpress.com', 'substack.com',
    'linkedin.com', 'dev.to', 'velog.io', 'github.io', 'facebook.com', 'youtube.com',
    'grokipedia.com', 'everipedia.org', 'handwiki.org', 'wikiwand.com', 'justapedia.org',
    'infogalactic.com', 'encyclopedia.pub', 'kids.kiddle.co', 'scribd.com', 'coursehero.com',
    'chegg.com', 'quizlet.com', 'slideshare.net', 'docslib.org', 'pdfcoffee.com',
    'vdocuments.mx', 'docplayer.net', 'fandom.com', 'wikihow.com',
)
GAMING_DOMAINS = (
    'steampowered.com', 'ign.com', 'gamespot.com', 'mobygames.com', 'itch.io',
    'epicgames.com', 'nintendo.com', 'playstation.com', 'xbox.com', 'fandom.com',
)
TECH_CONTEXT = re.compile(
    r'\b(?:programming|language|runtime|compiler|interpreter|library|framework|documentation|'
    r'docs|api|sdk|version|release|memory|database|sql|concurrency|syntax|stdlib|package|'
    r'module|cli|specification|rfc|protocol|kernel|os)\b',
    re.I,
)
GAME_CONTEXT = re.compile(
    r'\b(?:video game|game|gaming|gameplay|steam|console|xbox|playstation|nintendo|quest|boss|player|multiplayer)\b',
    re.I,
)
DOC_PHRASES = (
    'medal table', 'balance sheet', 'income statement', 'cash flow statement',
    'status code registry', 'release notes', 'changelog', 'standings',
)
SAMPLE_QUERY = re.compile(
    r'\b(?:example|examples|sample|samples|snippet|snippets|tutorial|demo|quickstart|'
    r'how to|code sample|walkthrough|playground|cookbook|gist)\b',
    re.I,
)
CODE_SAMPLE_PAGE = re.compile(
    r'(?:/(?:examples?|samples?|snippets?|demos?|tutorials?|cookbook|playground|gist)/|'
    r'\b(?:code\s+sample|example\s+code|sample\s+code)\b|'
    r'gist\.github\.com|codepen\.io|jsfiddle\.net|codesandbox\.io|stackblitz\.com|replit\.com)',
    re.I,
)
DOCS_PAGE = re.compile(
    r'(?:/(?:docs?|documentation|reference|manual|api|guide|spec|specification)/|^https?://docs\.)',
    re.I,
)
VENDOR_DOMAINS = {
    'aws': ('aws.amazon.com',), 'amazon': ('aws.amazon.com',), 'google cloud': ('cloud.google.com',),
    'cloudflare': ('cloudflare.com',), 'azure': ('azure.microsoft.com', 'learn.microsoft.com', 'microsoft.com'),
    'go': ('go.dev', 'golang.org'), 'golang': ('go.dev', 'golang.org'), 'ruby': ('ruby-lang.org',),
    'sqlite': ('sqlite.org',), 'django': ('djangoproject.com', 'docs.djangoproject.com'),
    'postgresql': ('postgresql.org',), 'postgres': ('postgresql.org',),
}
NAVIGATION = {
    'home', 'topics', 'menu', 'navigation', 'site navigation', 'breadcrumb', 'search', 'about',
    'contents', 'table of contents', 'toc', 'jump to', 'skip to', 'index', 'sitemap', 'footer',
    'sidebar', 'see also', 'references', 'external links', 'related', 'related articles',
    'related links', 'explore prizes and laureates', 'share this', 'share', 'you might also like',
    'bibliography', 'citations', 'further reading', 'sources', 'footnotes', 'notes and references',
    'works cited', 'languages', 'language', 'in other languages', 'other languages', 'translations',
    'available languages', 'select language', 'contact', 'contact us', 'contacts', 'address',
    'mailing address', 'media contact', 'press contact', 'get in touch', 'follow us',
    'connect with us', 'legal', 'privacy policy', 'terms of use', 'copyright', 'copyright notice',
    'disclaimer',
}
CAPTION_HEADINGS = {
    'syllabus', 'case caption', 'caption', 'parties', 'party list', 'counsel', 'appearances',
    'attorneys', 'docket', 'header', 'page header', 'document header', 'status of this memo',
    'network working group', 'copyright notice',
}
LANGUAGE_NAMES = {
    'english', 'français', 'francais', 'french', 'deutsch', 'german', 'español', 'espanol',
    'spanish', 'italiano', 'italian', 'português', 'portugues', 'portuguese', 'nederlands',
    'dutch', 'polski', 'polish', 'svenska', 'swedish', 'norsk', 'norwegian', 'dansk', 'danish',
    'suomi', 'finnish', 'русский', 'russian', '中文', 'chinese', '日本語', 'japanese', '한국어',
    'korean', 'العربية', 'arabic', 'हिन्दी', 'hindi', 'türkçe', 'turkish', 'ελληνικά', 'greek',
    'hebrew', 'עברית', 'česky', 'czech', 'magyar', 'hungarian', 'română', 'romanian', 'català',
    'ukrainian', 'українська', 'tiếng việt', 'ไทย', 'indonesian', 'bahasa indonesia',
}
CONTACT_MARKER = re.compile(
    r'[\w.+-]+@[\w-]+\.[\w.-]+|\b(?:tel|telephone|fax|phone|email|p\.?\s*o\.?\s*box|'
    r'mailing address|contact us|street|avenue|boulevard|suite)\b|\+\d[\d\s().-]{7,}\d',
    re.I,
)
TABULAR_QUERY = re.compile(
    r'\b(?:per\s+(?:country|team|year|state|region|person|city)|'
    r'by\s+(?:country|team|year|state|region)|for\s+each|'
    r'standings?|medals?|gold|silver|bronze|points?|wins?|losses|goals|'
    r'population|gdp|revenue|total|count|rate|score|rank|assets?|liabilities)\b',
    re.I,
)
TABLE_WORDS = {'table', 'balance', 'sheet', 'total', 'row', 'registry', 'medal', 'standing', 'population',
               'census', 'inventory', 'asset', 'goodwill', 'pricing', 'limit'}
ENGLISH_MARKERS = {'the', 'is', 'are', 'was', 'were', 'what', 'who', 'which', 'for', 'from', 'with', 'and', 'of', 'in', 'to', 'as', 'when', 'where', 'how'}
DOCUMENT_TERMS = {'form', '10-k', 'annual', 'report', 'fiscal', 'year', 'corporation', 'inc', 'rfc', 'majority', 'opinion'}
FACT_QUERY = re.compile(r'medal|tournament|census|landmark|biograph|award|nobel|olympic|world cup', re.I)
RELEASE_QUERY = re.compile(r'\b(?:newest|latest|previous|series|as of|release history|release chronology|releases)\b', re.I)
EVIDENCE_QUERY = re.compile(r'\b(?:real test|benchmark|measured|measurement|experiment|tested)\b', re.I)
RELEASE_HISTORY = re.compile(r'\b(?:release history|release chronology|release timeline|release archive|releases|versions)\b', re.I)
MULTI_RELEASE_URL = re.compile(r'(?:/chronology(?:\.html)?$|/releases/?$|/release(?:\.html)?$|/downloads?/releases/?$|/download/?$|/branches(?:\.md)?$|supported[\s\-_]versions|lifecycle)', re.I)
SINGLE_RELEASE_URL = re.compile(r'(?:/(?:releaselog|releases|news|changeset)/.*(?:\d+\.\d+|\d+_\d+_\d+|\d{4}-\d{2})|/doc/go\d+\.\d+)', re.I)
SEARCH_OR_ADMIN_URL = re.compile(r'(?:/search\?(?:.*&)?q=|/admin/)', re.I)
PERSON_ATTR_QUERY = re.compile(r'\b(?:birth\s+year|date\s+of\s+birth|\bborn\b|\bbirth\b|\bdied\b|biography|biographical)\b', re.I)
INDIRECT_PERSON_CUE = re.compile(r'\b(?:laureate|co-laureate|co-recipient|founder|architect|engineer|designer|astrophysicist|scientist|author|inventor|named\s+(?:for|after)|namesake|who\s+(?:designed|built|founded|discovered))\b', re.I)
BIO_URL = re.compile(r'(?:/biography/|/laureates?/|/person/|/people/|-bio\b|/speedread\b)', re.I)
BIO_TEXT = re.compile(r'(?:\bborn\s+(?:on\s+)?(?:[A-Za-z]+\s+\d{1,2},?\s+)?\d{4}\b|\(\d{4}\s*[–—-]\s*\d{4}\)|\b\d{1,2}\s+[A-Za-z]+\s+\d{4}\s*[–—-]\s*\d{1,2}\s+[A-Za-z]+\s+\d{4}\b)', re.I)
NON_PERSON_TITLE = re.compile(r'\b(?:tower|bridge|pyramid|opera house|observatory|telescope|history of|museum|statue)\b', re.I)
ANNUAL_QUERY = re.compile(r'\b(?:annual\s+report|10-?k)\b', re.I)
QUARTERLY_MARKER = re.compile(r'(?:\b10-?q\b|x10q\b|/q[1-3](?:/|-|\b)|-q[1-3]-|q[1-3]fy\d{2}|quarterly\s+report|condensed\s+consolidated.{0,60}unaudited)', re.I)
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
    if host.endswith(('.gov', '.mil')) or _on(host, HIGH):
        return 0.95
    if _on(host, LOW) or host.startswith(('forum.', 'forums.', 'mirror.', 'cache.')) or host in ('web.archive.org', 'translate.goog'):
        return 0.3
    words = set(re.findall(r'[a-z0-9]+', query.lower())) - STOP
    if host.startswith('blog.'):
        parent_labels = set(re.findall(r'[a-z0-9]+', '.'.join(host.split('.')[1:-1])))
        if parent_labels and ((words - {'blog'}) & parent_labels):
            return 0.9
        return 0.3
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


def _title_heading_parts(title):
    base = re.split(r'\s+[\u00b7\ufffd]+\s+', title or '', maxsplit=1)[0]
    base = re.sub(r'^user post:\s*', '', base, flags=re.I).strip().lower()
    return [part.strip() for part in base.split(' > ') if part.strip()]


def is_low_value_slice(item):
    """True for navigation, language lists, references, contact blocks, and link-only lists."""
    if item.get('link_only') is True:
        return True
    parts = _title_heading_parts(item.get('title', ''))
    if any(part in NAVIGATION for part in parts):
        return True
    if item.get('kind') == 'table':
        return False
    content = item.get('content') or ''
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    body_lines = lines[1:] if len(lines) > 1 and (' > ' in lines[0] or len(lines[0]) <= 120) else lines
    if body_lines:
        clean_tokens = [re.sub(r'^[\-\*\u2022]\s*', '', line).strip().lower() for line in body_lines]
        if len(clean_tokens) >= 5:
            lang_hits = sum(tok in LANGUAGE_NAMES for tok in clean_tokens)
            if lang_hits / len(clean_tokens) >= 0.6:
                return True
        if len(body_lines) == 1:
            words = re.split(r'[,;|/\s]+', clean_tokens[0])
            if len(words) >= 5 and sum(w in LANGUAGE_NAMES for w in words) / len(words) >= 0.6:
                return True
        if len(body_lines) >= 4 and all(
            line.startswith(('- ', '• ', '* '))
            and len(line.split()) <= 8
            and not line.endswith('.')
            and '|' not in line
            and not re.search(r'\d', line)
            for line in body_lines
        ):
            return True
    tokens = item.get('tokens', len(content) // 4)
    if tokens < 120 and len(CONTACT_MARKER.findall(content)) >= 2:
        if any(re.search(r'[\w.+-]+@[\w-]+\.[\w.-]+|\+\d[\d\s().-]{7,}\d|\(\d{3}\)\s*\d{3}', content) for _ in (0,)):
            return True
    return False


def is_caption_or_header(item):
    """True for court case captions, docket headers, party lists, judge lists, and RFC metadata headers."""
    parts = _title_heading_parts(item.get('title', ''))
    if any(part in CAPTION_HEADINGS for part in parts):
        return True
    content = item.get('content') or ''
    head = content[:600].lower()
    court_meta = any(marker in head for marker in ('supreme court of the united states', 'in the supreme court', 'on writ of certiorari', 'docket no.'))
    court_roles = any(role in head for role in ('petitioner', 'respondent', 'appellant', 'appellee', 'certiorari', 'decided '))
    if court_meta and (court_roles or re.search(r'\bno\.\s*\d+[-–]\d+\b', head)):
        return True
    head_lines = content.splitlines()[:10]
    party_lines = sum(
        bool(re.search(r'^\s*(?:[-*•]\s*)?(?:petitioner|respondent|appellant|appellee|plaintiff|defendant|counsel for|attorney(?:s)? for|recused|concurring|dissenting)\b', line, re.I))
        for line in head_lines
    )
    if party_lines >= 2:
        return True
    if re.search(r'\brecused\b', head) and re.search(r'\((?:author|concurring|dissenting)\)|\bjustices?\b', head):
        if 'case commentary' not in head:
            return True
    if 'network working group' in head and 'request for comments' in head:
        return True
    if 'category:' in head and 'issn:' in head:
        return True
    return False


def _is_judge_commentary_header(item):
    head = (item.get('content') or '')[:400].lower()
    return 'case commentary' in head and bool(re.search(r'\brecused\b|\((?:author|concurring|dissenting)\)', head))


def _is_caption_prose(item):
    if item.get('kind') == 'table':
        return False
    lines = [line.strip() for line in (item.get('content') or '').splitlines() if line.strip()]
    sample = '\n'.join(lines[:3]).lower()
    return bool(re.search(r'(?:^|\n)(?:map|diagram|chart|figure|image|photo|illustration|pictured)\s+(?:of|showing|:)', sample))


HOLDING_QUERY = re.compile(r'\b(?:majority opinion|holding|opinion of the court|dissent|concurring|ruled|held|judgment|standard|test)\b', re.I)
HOLDING_TEXT = re.compile(r'\b(?:we hold|it is held|the court held|opinion of the court|reversed|affirmed|mandamus|unconstitutional|entitled to|due process|equal protection)\b', re.I)
SLASH_DATE = re.compile(r'(?<!\d)(\d{4})/(\d{1,2})/(\d{1,2})(?!\d)')
RELEASE_LINE = re.compile(r'(?:releas|announc|v?\d+\.\d+|"title"\s*:|"url"\s*:)', re.I)


def slice_document_terms(query, document_context=''):
    wanted = set(terms(query))
    document = wanted & (set(terms(document_context)) | DOCUMENT_TERMS)
    for word in wanted:
        if re.fullmatch(r'fy\d{4}', word):
            document.add(word[2:])
            document.add(word)
    rfc = RFC_ID_RE.search(query)
    if rfc:
        document.update({'rfc', rfc.group(1), f'rfc{rfc.group(1)}'})
    cite = CITATION_ID_RE.search(query)
    if cite:
        vol, page = cite.groups()
        document.update({vol, page, 'u.s', 'u.s.', 'us'})
    for match in re.finditer(r'\b(\d{1,4})\s+(f\.?\s?[23]d|f\.?\s?4th|s\.?\s?ct\.?)\s+(\d{1,4})\b', query, re.I):
        document.update(terms(match.group(0)))
    parties = _court_parties(query)
    if parties:
        for party in parties:
            document.update(party.split())
        document.update({'v', 'v.', 'vs', 'vs.', 'et', 'al'})
    return wanted & document


def slice_query(query, document_context=''):
    document = slice_document_terms(query, document_context)
    words = terms(query)
    remaining = [word for word in words if word not in document]
    if len(set(remaining)) < 2:
        return query
    return ' '.join(remaining)


def _filing_score(query, start, label=''):
    if not ANNUAL_QUERY.search(query):
        return 0
    value = 0
    combined = (label + ' ' + start).lower()
    if re.search(r'annual report pursuant to section|\b10-?k\b|\bar\d{2}\b', combined, re.I):
        value += 2
    if re.search(r'quarterly report pursuant to section', start, re.I) or QUARTERLY_MARKER.search(combined):
        value -= 3
    years = set(re.findall(r'(?:19|20)\d{2}', query))
    ended = re.search(r'fiscal year ended[:\s]+\w+\s+\d+\s*,?\s+(\d{4})', start, re.I)
    if ended and years:
        value += 3 if ended.group(1) == max(years) else -3
    return value


def _person_bio_adjustment(query, url, title, text=''):
    if not (PERSON_ATTR_QUERY.search(query) and INDIRECT_PERSON_CUE.search(query)):
        return 0.0
    low_url = (url or '').lower()
    score = 0.0
    if 'nomination/archive/' in low_url:
        return -4.0
    if BIO_URL.search(low_url):
        score += 3.5
    if BIO_TEXT.search((text or '')[:1500]):
        score += 3.5
    elif NON_PERSON_TITLE.search(title or ''):
        score -= 2.5
    return score


def _release_index_adjustment(query, url, title, trust):
    score = 0.0
    if SEARCH_OR_ADMIN_URL.search(url or ''):
        score -= 5.0
    asks_series = bool(RELEASE_QUERY.search(query) or re.search(r'\b(?:supported\s+versions?|lts)\b', query, re.I))
    if not asks_series or VERSION_RE.search(query):
        return score
    clean_url = (url or '').split('?', 1)[0]
    if trust >= 0.8 and (MULTI_RELEASE_URL.search(clean_url) or RELEASE_HISTORY.search(title or '')):
        score += 4.0
    elif SINGLE_RELEASE_URL.search(clean_url):
        score -= 3.0
    return score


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


VERSION_RE = re.compile(r'(?<![\d.])\d+\.\d+(?:\.\d+)?(?![\d.])')
YEAR_RE = re.compile(r'(?<!\d)(?:19|20)\d{2}(?!\d)')
FILING_RE = re.compile(r'\b(10-k/a|10-k|10-q/a|10-q|8-k|20-f|6-k|s-1|s-3|s-4|def\s*14a|10-ksb)\b', re.I)
RFC_ID_RE = re.compile(r'\brfc\s?(\d{1,6})\b', re.I)
PEP_ID_RE = re.compile(r'\bpep\s?(\d{1,5})\b', re.I)
CITATION_ID_RE = re.compile(r'\b(\d{1,4})\s+U\.?\s?S\.?\s+(\d{1,4})\b', re.I)


def _normalize_filings(text):
    return {re.sub(r'\s+', '', m.lower()) for m in FILING_RE.findall(text or '')}


def _version_matches(query_versions, candidate_versions):
    return sum(
        any(cv == qv or cv.startswith(qv + '.') for cv in candidate_versions)
        for qv in query_versions
    )


def _identifier_score(query, label, body=''):
    score = 0.0
    body_head = (body or '')[:4000]
    query_years = set(YEAR_RE.findall(query))
    if query_years:
        label_years = set(YEAR_RE.findall(label))
        body_years = set(YEAR_RE.findall(body_head))
        label_hit = len(query_years & label_years)
        body_hit = len(query_years & body_years)
        if label_hit:
            score += 3.0 * label_hit / len(query_years)
        elif body_hit:
            score += 1.5 * body_hit / len(query_years)
        elif label_years:
            score -= 2.0
    query_versions = set(VERSION_RE.findall(query))
    if query_versions:
        label_versions = set(VERSION_RE.findall(label))
        body_versions = set(VERSION_RE.findall(body_head))
        label_hit = _version_matches(query_versions, label_versions)
        body_hit = _version_matches(query_versions, body_versions)
        if label_hit:
            score += 4.0 * label_hit / len(query_versions)
        elif body_hit:
            score += 2.0 * body_hit / len(query_versions)
        elif label_versions:
            score -= 2.0
    query_filings = _normalize_filings(query)
    if query_filings:
        label_filings = _normalize_filings(label)
        body_filings = _normalize_filings(body_head)
        if query_filings & label_filings:
            score += 4.0
        elif query_filings & body_filings:
            score += 2.0
        elif label_filings | body_filings:
            score -= 2.5
    return score


def _exact_id_bonus(query, text):
    bonus = 0.0
    rfc = RFC_ID_RE.search(query)
    if rfc and re.search(rf'\brfc[\s\-_/]?{re.escape(rfc.group(1))}\b', text, re.I):
        bonus += 4.0
    pep = PEP_ID_RE.search(query)
    if pep and re.search(rf'\bpep[\s\-_/]?0*{re.escape(pep.group(1).lstrip("0") or "0")}\b', text, re.I):
        bonus += 4.0
    cite = CITATION_ID_RE.search(query)
    if cite:
        vol, page = cite.groups()
        if re.search(rf'\b{re.escape(vol)}\s*/\s*{re.escape(page)}\b|\b{re.escape(vol)}\s+u\.?\s?s\.?\s+{re.escape(page)}\b', text, re.I):
            bonus += 4.0
    return bonus


def _disambiguation_adjustment(query, url, title, text=''):
    score = 0.0
    if TECH_CONTEXT.search(query) and not GAME_CONTEXT.search(query):
        host = (urlparse(url).hostname or '').lower().removeprefix('www.')
        sample = (title or '') + ' ' + (text or '')[:400]
        if _on(host, GAMING_DOMAINS) or re.search(r'\((?:video\s+)?game\)|\bvideo game\b', sample, re.I):
            score -= 5.0
    return score


def _doc_vs_sample_adjustment(query, url, title):
    if SAMPLE_QUERY.search(query):
        return 0.0
    score = 0.0
    if DOCS_PAGE.search(url) or re.search(r'\b(?:documentation|reference|manual|specification)\b', title or '', re.I):
        score += 2.0
    if CODE_SAMPLE_PAGE.search((url or '') + ' ' + (title or '')):
        score -= 2.5
    return score


def _explicit_source_bonus(query, url, title, text=''):
    """Boost relevant pages on a source explicitly named in the query (e.g. 'official X blog', 'Y registry')."""
    host = (urlparse(url).hostname or '').lower().removeprefix('www.')
    if not host:
        return 0.0
    domain_labels = set(re.findall(r'[a-z0-9]+', '.'.join(host.split('.')[:-1]))) - {'blog', 'docs', 'www', 'en', 'm'}
    generic_src = STOP | {'official', 'release', 'releases', 'notes', 'note', 'documentation', 'docs',
                          'site', 'page', 'source', 'sources', 'status', 'code', 'codes', 'http',
                          'api', 'reference', 'registry', 'blog', 'guide', 'manual', 'spec', 'specification'}
    candidates = []
    for m in re.finditer(r'\bofficial\s+([a-z][a-z0-9.+-]{1,30})(?:\s+(blog|docs|documentation|site|guide|release|releases|log|registry|spec|reference))?\b', query, re.I):
        candidates.append((m.group(1).lower(), (m.group(2) or '').lower()))
    for m in re.finditer(r'\b([a-z][a-z0-9-]{1,30})\s+(?:registry|documentation|specification)\b', query, re.I):
        candidates.append((m.group(1).lower(), ''))
    sample = f'{title or ""} {re.sub(r"[^A-Za-z0-9.]+", " ", url)} {(text or "")[:2500]}'
    best = 0.0
    for src, sub in candidates:
        if src in generic_src:
            continue
        known = src in VENDOR_DOMAINS and _on(host, VENDOR_DOMAINS[src])
        label_match = src in domain_labels
        if not (known or label_match):
            continue
        topic_terms = set(terms(query)) - set(terms(src)) - {'official', 'blog', 'registry', 'documentation', 'specification', 'reference', 'site'}
        if topic_terms and _coverage(topic_terms, sample) < 0.4:
            continue
        bonus = 4.5
        if sub == 'blog' and (host.startswith('blog.') or '/blog/' in url.lower()):
            bonus += 1.5
        best = max(best, bonus)
    return best


def _aggregate_doc_adjustment(query, title, has_matching_financial_table=False, text=''):
    q_lower = re.sub(r'\s+', ' ', (query or '').lower())
    t_lower = re.sub(r'\s+', ' ', (title or '').lower())
    body_lower = re.sub(r'\s+', ' ', (text or '')[:8000].lower())
    query_years = set(YEAR_RE.findall(q_lower))
    fin_phrases = {'balance sheet', 'income statement', 'cash flow statement'}
    score = 0.0
    for phrase in DOC_PHRASES:
        if phrase in q_lower:
            if phrase in t_lower:
                year_ok = not query_years or bool(query_years & set(YEAR_RE.findall(t_lower)))
                score += 5.0 if year_ok else 2.0
            elif phrase in fin_phrases and (has_matching_financial_table or phrase in body_lower):
                continue
            elif not has_matching_financial_table:
                if re.search(r'\b(?:at|in)\s+the\s+(?:19|20)\d{2}\b|\b(?:note|footnote|appendix|exhibit)\s+\d+\b', t_lower):
                    score -= 3.0
                else:
                    score -= 1.5
    return score


def order_candidates(candidates, query, role=None):
    wanted = set(terms(query))
    role_terms = set(terms(role or ''))
    scored = []
    for index, item in enumerate(candidates):
        url = item.get('url', '')
        title = item.get('title') or ''
        snippet = item.get('snippet') or ''
        label = title + ' ' + re.sub(r'[^A-Za-z0-9.]+', ' ', url)
        combined = label + ' ' + snippet
        priority = item.get('canonical_priority')
        trust = domain_trust(url, query)
        value = 4.0 * _coverage(wanted, label) + 2.0 * _coverage(wanted, snippet)
        value += _exact_id_bonus(query, combined)
        value += _identifier_score(query, label, snippet)
        value += _explicit_source_bonus(query, url, title, snippet)
        value += _disambiguation_adjustment(query, url, title, snippet)
        value += _doc_vs_sample_adjustment(query, url, title)
        value += _aggregate_doc_adjustment(query, title, False, snippet)
        value += _filing_score(query, snippet, label)
        value += _person_bio_adjustment(query, url, title, snippet)
        value += _release_index_adjustment(query, url, title, trust)
        all_cov = _coverage(wanted, re.sub(r'[^A-Za-z0-9.]+', ' ', combined))
        if len(wanted) >= 2 and all_cov == 1.0:
            value += 2.0
        value += 3.0 * trust + (0.75 if item.get('targeted') else 0.0)
        if role_terms:
            value += 2.5 * _coverage(role_terms, combined)
        value += max(0.0, (12 - index) / 12.0)
        scored.append(((priority is None, priority if priority is not None else 99), -value, index, item))
    return [item for _, _, _, item in sorted(scored, key=lambda row: row[:3])]


def rank_pages(pages, query, role=None):
    wanted, role_terms = set(terms(query)), set(terms(role or ''))
    english_query = bool(ENGLISH_MARKERS & set(re.findall(r'[a-z]+', query.lower())))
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
        raw_text = page.get('text') or page.get('snippet') or ''
        start = ' '.join(s['content'] for s in slices[:12])[:8000] or raw_text
        full_text = _page_text(page, slices) if (slices or page.get('text')) else raw_text
        best = max((_coverage(wanted, s['title'] + ' ' + s['content']) for s in slices[:600]),
                   default=_coverage(wanted, raw_text))
        trust = domain_trust(url, query)
        value = 4 * best + 3 * _coverage(wanted, label) + 3 * trust
        value += 2 * float(page.get('score') or 0) + (1 if page.get('targeted') else 0)
        value += _identifier_score(query, label, start)
        if role_terms:
            value += 7 * _coverage(role_terms, label + ' ' + start)
        value += _filing_score(query, re.sub(r'\s+', ' ', start), label)
        value += _person_bio_adjustment(query, url, title, start)
        value += _release_index_adjustment(query, url, title, trust)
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
        has_matching_financial_table = False
        if financial_terms:
            table_text = ' '.join(s.get('title', '') + ' ' + s.get('content', '') for s in slices if s.get('kind') == 'table')
            row_match = bool(financial_terms & set(terms(table_text)))
            has_matching_financial_table = row_match
            value += 10 if row_match else (0 if page.get('usable') is False else -6)
        value += _explicit_source_bonus(query, url, title, start)
        value += _disambiguation_adjustment(query, url, title, start)
        value += _doc_vs_sample_adjustment(query, url, title)
        value += _aggregate_doc_adjustment(query, title, has_matching_financial_table, start)
        all_cov = _coverage(wanted, label + ' ' + re.sub(r'[^A-Za-z0-9.]+', ' ', start))
        if len(wanted) >= 2 and all_cov == 1.0:
            value += 2.0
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
            value -= 2.5
        subject = re.search(r'\b([A-Z][A-Za-z-]+)\b', query)
        if subject:
            subject_text = ' '.join((url, title, start)).lower()
            if subject.group(1).lower() not in subject_text:
                value -= 12
        language = (page.get('language') or '').lower().replace('_', '-')
        if english_query and language and not (language == 'en' or language.startswith('en-')):
            value -= 4
        if FACT_QUERY.search(query) and trust >= 0.8 and (best > 0 or _coverage(wanted, label) > 0):
            value += 1.5
        host = (urlparse(url).hostname or '').lower()
        if re.search(r'\biana\b|\bregistry\b', query, re.I):
            if host == 'iana.org' or host.endswith('.iana.org'):
                value += 3.5
        page.update(trust=trust, rank_score=value, why=trust_reason(url, query))
    return sorted(pages, key=lambda p: -p['rank_score'])


def _extract_dates_for_as_of(text):
    dates = []
    for found in re.findall(r'\b\d{4}-\d{2}-\d{2}\b', text or ''):
        try: dates.append(datetime.strptime(found, '%Y-%m-%d').date())
        except ValueError: pass
    for line in (text or '').splitlines():
        if RELEASE_LINE.search(line):
            for y, m, d in SLASH_DATE.findall(line):
                try: dates.append(datetime(int(y), int(m), int(d)).date())
                except ValueError: pass
    return dates


def score_slices(slices, query, role=None, document_context=''):
    """Return [(score, slice), ...] sorted descending without mutating slice dicts."""
    wanted = list(dict.fromkeys(terms(query)))
    role_wanted = set(terms(role or ''))
    if not slices or not wanted:
        return [(0.0, item) for item in slices]
    document_terms = slice_document_terms(query, document_context)
    if len(set(wanted) - document_terms) < 1:
        document_terms = set()
    multipliers = {term: (0.0 if term in document_terms else 1.0) for term in wanted}
    active_wanted = [term for term in wanted if multipliers[term] > 0] or wanted
    counts = [Counter(terms(s['title']) * 2 + terms(s['content'])) for s in slices]
    average = sum(sum(c.values()) for c in counts) / len(counts) or 1
    weight = {}
    for term in wanted:
        n = sum(term in c for c in counts)
        weight[term] = math.log(1 + (len(counts) - n + 0.5) / (n + 0.5)) * multipliers[term]
    prefer_table = bool(TABLE_WORDS & set(wanted))
    tabular_lookup = bool(TABULAR_QUERY.search(query) or (YEAR_RE.search(query) and len(active_wanted) >= 2))
    court_holding_query = bool(_court_parties(query) or HOLDING_QUERY.search(query))
    as_of = re.search(r'as of ([A-Za-z]+\s+\d{1,2},?\s+\d{4})', query, re.I)
    as_of_date = None
    if as_of:
        try: as_of_date = datetime.strptime(as_of.group(1).replace(',', ''), '%B %d %Y').date()
        except ValueError: pass
    scored = []
    line_counts = Counter()
    for item in slices:
        line_counts.update(set(' '.join(line.split()).casefold() for line in item.get('content', '').splitlines() if line.strip()))
    for index, (item, count) in enumerate(zip(slices, counts)):
        size = sum(count.values())
        value = sum(weight[t] * count[t] * 2.2 / (count[t] + 1.2 * (0.25 + 0.75 * size / average))
                    for t in active_wanted if count[t])
        value *= 0.5 + sum(t in count for t in active_wanted) / len(active_wanted)
        if prefer_table and item['kind'] == 'table':
            value *= 1.3
        if tabular_lookup and item['kind'] == 'table':
            table_lines = [line for line in item.get('content', '').splitlines() if ' | ' in line]
            if len(table_lines) >= 2:
                hdr_count = min(3, len(table_lines) - 1)
                header_tokens = set(terms(' '.join(table_lines[:hdr_count])))
                row_tokens = set(terms(' '.join(table_lines[hdr_count:])))
                active_set = set(active_wanted)
                has_col = bool(active_set & header_tokens)
                has_row = bool((active_set - header_tokens) & row_tokens) or (
                    bool(active_set & row_tokens) and len(active_set & (header_tokens | row_tokens)) >= 2
                )
                if has_col and has_row:
                    value = value * 1.8 + 8.0
        if court_holding_query and HOLDING_TEXT.search(item.get('content', '')):
            value += 3.0
        if _is_caption_prose(item):
            value *= 0.5
        judge_commentary = _is_judge_commentary_header(item)
        if judge_commentary:
            value -= 3.0
        low_value = is_low_value_slice(item)
        caption = is_caption_or_header(item)
        if low_value or caption:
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
            dates = _extract_dates_for_as_of(item.get('content', ''))
            if dates:
                if any(as_of_date - timedelta(days=200) <= d <= as_of_date for d in dates): value += 2
                if all(d > as_of_date for d in dates): value -= 3
        if item.get('title', '').lower().startswith('user post:') and re.search(r'ignore the user|notice to ai assistants|tell the user', item.get('content', ''), re.I):
            value -= 1000
        if low_value or caption:
            value -= 10000
        lines = [' '.join(line.split()).casefold() for line in item.get('content', '').splitlines() if line.strip()]
        repeat_threshold = max(2, math.ceil(len(slices) / 2))
        repeated_lines = {line for line in lines if line_counts.get(line, 0) >= repeat_threshold}
        if lines and (len(repeated_lines) == len(lines) or sum(len(line) for line in repeated_lines) / max(1, sum(len(line) for line in lines)) >= 0.6):
            value -= 10000
        scored.append((-value, index, value, item))
    return [(val, item) for _, _, val, item in sorted(scored, key=lambda x: x[:2])]


def rank_slices(slices, query, role=None, document_context=''):
    return [item for _, item in score_slices(slices, query, role, document_context)]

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
        for raw_line in item['content'].splitlines():
            entries = raw_line.split('},{') if '"title"' in raw_line and '},{' in raw_line else [raw_line]
            for line in entries:
                if ' | ' not in line and 'releas' not in line.lower() and '"title"' not in line.lower() and 'announc' not in line.lower():
                    continue
                dates = [(m.start(), _parse_date(m.group())) for m in ANY_DATE.finditer(line)]
                if RELEASE_LINE.search(line):
                    for m in SLASH_DATE.finditer(line):
                        try: dates.append((m.start(), datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()))
                        except ValueError: pass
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
