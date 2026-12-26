import json
import os
import time
from pathlib import Path
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser

CACHE_PATH = Path('.cache/search.json')
TTL_SECONDS = 7 * 24 * 60 * 60

def _get(key):
    try:
        value = json.loads(CACHE_PATH.read_text()).get(key)
        return value['items'] if value and time.time()-value['time'] < TTL_SECONDS else None
    except (OSError, ValueError, KeyError):
        return None

def _put(key, items):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try: data = json.loads(CACHE_PATH.read_text())
    except (OSError, ValueError): data = {}
    data[key] = {'time':time.time(), 'items':items}
    CACHE_PATH.write_text(json.dumps(data))

def expanded(query, role):
    return f'{query} official' if role else f'{query} official'

def targeted_query(query):
    q=query.lower()
    if any(x in q for x in ('court','citation','opinion','case law')): return query, ['law.cornell.edu','supreme.justia.com','law.justia.com','courtlistener.com']
    if any(x in q for x in ('10-k','10k','annual report','balance sheet')): return query, ['sec.gov']
    if any(x in q for x in ('rfc','registry')): return query, ['rfc-editor.org','datatracker.ietf.org','iana.org']
    if any(x in q for x in ('release','version','proposal','rfc')): return query, []
    if any(x in q for x in ('sports','census','award','biography','landmark')): return query, ['wikipedia.org']
    return f'{query} official', []

def parse_site(html, base):
    tree = LexborHTMLParser(html); items=[]
    for li in tree.css('ol li'):
        a=li.css_first('a[href]')
        if not a: continue
        tm=li.css_first('time[datetime]'); p=li.css_first('p')
        items.append({'url':urljoin(base,a.attributes['href']), 'title':a.text(strip=True), 'date':tm.attributes.get('datetime') if tm else None, 'snippet':p.text(strip=True) if p else ''})
    return items

async def tavily(query, role=None, client=None):
    key=query+'\0'+str(role); cached=_get(key)
    if cached is not None:
        import logging
        logging.getLogger('agent-search').info(json.dumps({'event':'search_cache_hit','key':key}))
        return cached
    api_key=os.getenv('TAVILY_API_KEY')
    if not api_key: return []
    own=client is None; client=client or httpx.AsyncClient()
    try:
        res=await client.post('https://api.tavily.com/search', json={'api_key':api_key,'query':expanded(query,role),'search_depth':'basic','max_results':10,'include_answer':False}, timeout=5)
        res.raise_for_status(); items=res.json().get('results',[])[:10]; _put(key,items); return items
    except Exception: return []
    finally:
        if own: await client.aclose()

async def site_search(base, query, client=None):
    own=client is None; client=client or httpx.AsyncClient(timeout=5)
    try:
        res=await client.get(base, params={'q':query}); res.raise_for_status()
        if 'json' in res.headers.get('content-type',''):
            obj=res.json(); return obj if isinstance(obj,list) else obj.get('results',[])
        return parse_site(res.text,str(res.url))
    finally:
        if own: await client.aclose()

async def search(query, role=None, source=None, client=None):
    second,domains=targeted_query(query)
    if role:
        topics={'finance':'pricing and billing','engineering':'limits quotas and runtime','security':'isolation encryption and compliance'}
        topic=topics.get(role.lower(),role)
        generic={'review','launch','production','the','a','an','for','of','and'}
        product=' '.join(w for w in query.split() if w.lower() not in generic)
        second=f'{product} {topic}'
        domains=[]
    queries=[query, second]
    if source and source.get('search_url'):
        import asyncio
        groups=await asyncio.gather(*(site_search(source['search_url'],q,client) for q in queries),return_exceptions=True)
        all_items=[i for group in groups if not isinstance(group,Exception) for i in group]
    else:
        import asyncio
        async def one(q,include):
            if not os.getenv('TAVILY_API_KEY'): return []
            key=q+'\0'+str(role)+'\0'+','.join(include)
            cached=_get(key)
            if cached is not None:
                import logging
                logging.getLogger('agent-search').info(json.dumps({'event':'search_cache_hit','query':q}))
                return cached
            own=client is None; c=client or httpx.AsyncClient()
            try:
                res=await c.post('https://api.tavily.com/search',json={'api_key':os.getenv('TAVILY_API_KEY'),'query':q,'search_depth':'basic','max_results':10,'include_answer':False,**({'include_domains':include} if include else {})},timeout=5)
                res.raise_for_status(); items=res.json().get('results',[])[:10]; _put(key,items); return items
            except Exception:return []
            finally:
                if own: await c.aclose()
        groups=await asyncio.gather(one(query,[]),one(second,domains))
        all_items=groups[0]+groups[1]
    merged={}
    for item in all_items:
        if item.get('url'): merged.setdefault(item['url'],item)
    return list(merged.values())

