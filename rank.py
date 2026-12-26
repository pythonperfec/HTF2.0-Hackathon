import re
from urllib.parse import urlparse

PRIMARY_HOSTS = ('.gov', '.edu', '.int')
OFFICIAL_WORDS = ('official', 'ministry', 'department', 'university', 'agency', 'organization')
COURT_HOSTS = ('courtlistener.com','justia.com','law.cornell.edu')
STANDARD_HOSTS = ('iso.org','rfc-editor.org','ietf.org','iana.org')
ENCYCLOPEDIA_HOSTS = ('wikipedia.org','britannica.com','encyclopedia.com')
LOW_TRUST_HOSTS = ('medium.com','reddit.com','quora.com','blogspot.com','wordpress.com')

def domain_trust(url):
    host=(urlparse(url).hostname or '').lower().removeprefix('www.')
    if host.endswith('.gov') or host.endswith('.mil') or any(host==d or host.endswith('.'+d) for d in COURT_HOSTS+STANDARD_HOSTS): return .95
    if any(x in host for x in ('sec.gov','federalreserve.gov','ec.europa.eu')): return .95
    if any(host==d or host.endswith('.'+d) for d in ENCYCLOPEDIA_HOSTS): return .82
    if any(host==d or host.endswith('.'+d) for d in LOW_TRUST_HOSTS) or host.startswith(('blog.','forum.','forums.')): return .3
    if any(x in host for x in ('seo','content-farm','best-explainer')): return .3
    if host.endswith('.edu') or any(k in host for k in ('official','vendor','developer')): return .9
    return .5

def score(text, query, role=None, url='', title=''):
    words=re.findall(r'\w+',text.lower()); q=re.findall(r'\w+',query.lower())
    counts={w:words.count(w) for w in set(words)}
    value=sum(counts.get(w,0)*3 for w in q)
    if role:
        value += sum(counts.get(w,0)*30 for w in re.findall(r'\w+',role.lower()))
    host=urlparse(url).hostname or ''
    if any(host.endswith(s) for s in PRIMARY_HOSTS) or any(w in host for w in OFFICIAL_WORDS): value += 8
    value += min(5,sum(1 for _ in re.finditer(r'\b\d{4}\b|\b\d+(?:\.\d+)?\s?(?:kg|km|%|hours?)\b',text,re.I)))
    periods=re.findall(r'\b(?:FY\s*)?20\d{2}(?:[-/](?:20)?\d{2})?\b|\bv?\d+\.\d+(?:\.\d+)?\b',query,re.I)
    candidate=(title+' '+url+' '+text).lower()
    for period in periods:
        value += 12 if period.lower() in candidate else -10
    return value

def rank_pages(pages,query,role=None):
    for page in pages:
        page['trust']=domain_trust(page.get('url',''))
        page['score']=score(page.get('text',''),query,role,page.get('url',''),page.get('title',''))+page['trust']*20
    return sorted(pages,key=lambda p:(bool(p.get('usable',True)),p['score']),reverse=True)

def rank_slices(slices,query):
    terms=re.findall(r'\w+',query.lower())
    navigational={'home','topics','menu','navigation','search','about','contact'}
    def relevance(s):
        path=(s.get('title','')+' '+s.get('content','')).lower()
        title=s.get('title','').strip().lower()
        if title in navigational:return -1000
        return sum(path.count(term) for term in terms)+sum(2 for term in terms if term in title)
    return sorted(slices,key=relevance,reverse=True)

def trust_reason(url):
    trust=domain_trust(url)
    host=urlparse(url).hostname or url
    if trust>=.9:return f'High trust: official or primary source at {host}.'
    if trust>=.8:return f'Encyclopedia source at {host}.'
    if trust<=.3:return f'Lower trust: blog, forum, or user-published source at {host}.'
    return f'Unknown source domain {host}; moderate trust assigned.'

