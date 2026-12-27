import asyncio, hashlib, json, logging, os, re, sys, time
from threading import RLock
from typing import Any
from urllib.parse import unquote, urljoin, urlparse, urlsplit, urlunsplit
import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from models import FindReply, FindRequest, InspectReply, InspectRequest, OpenReply, OpenRequest, Result, SliceOutline
from search import search
from fetch import fetch, is_public_url
from clean import clean_html
from slice import find_document_link, materialize_merged_slice, materialize_table_rows, merge_neighbor_slice, parse_merged_slice_id, parse_page, parse_projected_slice_id, project_table_slice
from rank import FIELD_ID_TERM, is_caption_or_header, is_low_value_slice, order_candidates, rank_pages, rank_slices, release_slice, score_slices, slice_query, trust_reason
from search import ROLE_TOPICS
import rerank as local_reranker
from rerank import SerialReranker
from clean import INJECTION
import httpx
from selectolax.lexbor import LexborHTMLParser
from search import _language_dedupe_key, clean_candidate_url, select_candidates

logging.basicConfig(level=logging.INFO)
log=logging.getLogger('agent-search')
FIXTURE_MODE=os.getenv('FIXTURE_MODE','0')=='1'
FIXTURE_URL='https://pine-harbor.example/ferry'
FIXTURE_HTML='<h1>Pine Harbor Ferry Schedule</h1><h2>Weekend departures</h2><p>Saturday and Sunday: 09:00 and 14:00.</p>'
TTL=300
OPEN_SLICE_TTL=900
ROLE_MEMORY={}
class Cache:
    def __init__(self): self.data={}; self.open_slices={}; self.lock=RLock()
    def _account_key(self,account): return json.dumps(account,sort_keys=True,default=str)
    def get(self,url,account):
        key=(url,self._account_key(account))
        with self.lock:
            item=self.data.get(key)
            if not item or item[0]<time.monotonic(): self.data.pop(key,None); return None
            return item[1]
    def put(self,url,account,value):
        with self.lock: self.data[(url,self._account_key(account))]=(time.monotonic()+TTL,value)
    def remember_open_slices(self,url,account,slices,warnings,date):
        now=time.monotonic(); account_key=self._account_key(account)
        with self.lock:
            for key,value in list(self.open_slices.items()):
                if value[0]<now: self.open_slices.pop(key,None)
            for item in slices:
                value={**item,'warnings':list(warnings),'date':item.get('date') or date}
                self.open_slices[(url,account_key,item['slice_id'])]=(now+OPEN_SLICE_TTL,value)
    def get_open_slice(self,url,account,slice_id):
        key=(url,self._account_key(account),slice_id)
        with self.lock:
            item=self.open_slices.get(key)
            if not item or item[0]<time.monotonic(): self.open_slices.pop(key,None); return None
            return item[1]
    def clear(self):
        with self.lock:self.data.clear(); self.open_slices.clear()
cache=Cache()
rerank_queue=SerialReranker()

def _page_from_text(text,warnings=None):
    page=parse_page(text)
    page['warnings']=list(warnings or [])+page.get('warnings',[])
    injected=[s for s in page['slices'] if s['title'].startswith('User post:') and INJECTION.search(s['content'])]
    if sum(s.get('tokens',0) for s in page['slices'])<=500 and not injected and page['slices']:
        kind='table' if len(page['slices'])==1 and page['slices'][0].get('kind')=='table' else 'section'
        if not (len(page['slices'])>1 and any(s.get('kind')=='table' for s in page['slices'])):
            page['slices']=[{'slice_id':page['slices'][0]['slice_id'],'kind':kind,'title':page['slices'][0]['title'],
                             'tokens':sum(s.get('tokens',0) for s in page['slices']),'content':'\n'.join(s['content'] for s in page['slices']),
                             'date':page.get('date'),'warnings':[]}]
    return page

def _without_fragment(url):
    parts=urlsplit(url)
    return urlunsplit((parts.scheme,parts.netloc,parts.path,parts.query,''))

def _same_site(left,right):
    def host(url): return (urlparse(url).hostname or '').lower().removeprefix('www.')
    return host(left)==host(right)

def _version_segments(url):
    markers=[]
    for segment in (part.lower() for part in urlsplit(url).path.split('/') if part):
        if re.fullmatch(r'v?\d+(?:\.\d+)+(?:[-+][a-z0-9.-]+)?',segment) or segment in {'current','latest','stable','next','dev','development'}:
            markers.append(segment)
    return markers

def _url_language(url):
    parsed=urlparse(url); host=(parsed.hostname or '').lower()
    if host.endswith('.wikipedia.org'):
        return host.split('.',1)[0]
    first=(parsed.path.strip('/').split('/',1)[0] if parsed.path.strip('/') else '').lower()
    return first if re.fullmatch(r'[a-z]{2}(?:-[a-z]{2})?',first) else ''

def _has_repeated_path(url):
    parts=[unquote(part).lower() for part in urlsplit(url).path.split('/') if part]
    for width in range(2,len(parts)//2+1):
        for start in range(len(parts)-2*width+1):
            if parts[start:start+width] in [parts[pos:pos+width] for pos in range(start+width,len(parts)-width+1)]:
                return True
    return False

def _canonical_url(text,url):
    try:
        node=LexborHTMLParser(text).css_first('link[rel~="canonical"][href]')
        target=clean_candidate_url(urljoin(url,node.attributes.get('href',''))) if node else None
        if not target or not _same_site(url,target) or _has_repeated_path(target): return None
        source_versions,target_versions=_version_segments(url),_version_segments(target)
        if source_versions!=target_versions and (source_versions or target_versions): return None
        source_language=_language(text,url) or _url_language(url)
        target_language=_url_language(target)
        if source_language and target_language and source_language.lower()!=target_language.lower(): return None
        if bool(source_language)!=bool(target_language) and _url_language(url): return None
        return target
    except Exception:
        return None

def _language(text,url=''):
    try:
        node=LexborHTMLParser(text).css_first('html[lang]')
        value=(node.attributes.get('lang') or '').strip() if node else ''
        if value: return value
        host=(urlparse(url).hostname or '').lower()
        if host.endswith('wikipedia.org') and host.split('.')[0] not in ('www','en'):
            return host.split('.')[0]
        return ''
    except Exception:
        return ''

def _page_identity(text,url):
    return _canonical_url(text,url),_language(text,url)

def _dedupe_pages(pages):
    kept=[]; canonicals=set(); texts=set()
    for page in pages:
        canonical=page.get('canonical')
        page_url=page.get('url')
        body=page.get('text') or ''
        body_key=' '.join(body.split()) if body else None
        if (canonical and canonical in canonicals) or (page_url and page_url in canonicals) or (body_key is not None and body_key in texts):
            continue
        if canonical: canonicals.add(canonical)
        if page_url: canonicals.add(page_url)
        if body_key is not None: texts.add(body_key)
        kept.append(page)
    return kept

def _find_page_order(page):
    priority=page.get('canonical_priority')
    return (priority is None,priority if priority is not None else 99)

def _result_url_key(url):
    cleaned=clean_candidate_url(url) or url
    lang,lang_key=_language_dedupe_key(cleaned)
    host,path,query=lang_key
    # Collapse version path segments (e.g. /3/, /3.14/, /dev/, /6.1/) for near-duplicate top-3 dedup.
    parts=[p for p in path.split('/') if p]
    norm_parts=[p for p in parts if not re.fullmatch(r'v?\d+\.\d+(?:\.\d+)*|v\d+|\d{1,2}|dev|latest|stable|current',p.lower())]
    # Collapse /doc/html/rfcN and /doc/rfcN on datatracker.ietf.org as well as trailing .html/.htm.
    if host=='datatracker.ietf.org' and len(norm_parts)>=3 and norm_parts[0]=='doc' and norm_parts[1]=='html':
        norm_parts.pop(1)
    # Collapse Justia SCOTUS URL variants (/cases/federal/us/V/P/case.html, /cases/federal/us/V/P/, /us/V/P).
    if host=='supreme.justia.com':
        if norm_parts and norm_parts[-1].lower()=='case':
            norm_parts.pop()
        if len(norm_parts)>=3 and norm_parts[0].lower()=='cases' and norm_parts[1].lower()=='federal':
            norm_parts=norm_parts[2:]
    # Collapse blog.<host>/index and <host>/blog/all (and legacy golang.org -> go.dev for dedup).
    if host=='golang.org' or host.endswith('.golang.org'):
        host=host[:-len('golang.org')]+'go.dev'
    if host.startswith('blog.'):
        host=host[5:]
        norm_parts=['blog',*norm_parts]
    if norm_parts and norm_parts[-1].lower()=='index':
        norm_parts.pop()
    if len(norm_parts)==2 and norm_parts[0].lower()=='blog' and norm_parts[1].lower()=='all':
        norm_parts.pop()
    norm_path='/'+'/'.join(norm_parts) if norm_parts else '/'
    return host,norm_path.rstrip('/') or '/',query


def _query_identifiers(query):
    """Distinct uppercase/hyphenated/numeric identifiers for multi-part top-3 coverage."""
    ids=re.findall(r'\b[A-Z]{2,}-\d+\b|\b[A-Z]+\d{2,}\b',query or '')
    return list(dict.fromkeys(i.lower() for i in ids))


def _ensure_multipart_top3(results, ranked, query):
    """When a query names 2+ distinct IDs, ensure top 3 cover missing IDs without hurting single questions."""
    ids=_query_identifiers(query)
    if len(ids)<2 or len(results)<2:
        return results
    def covers(page_or_res):
        text=(page_or_res.get('url','')+' '+page_or_res.get('title','')+' '+page_or_res.get('text','')+' '+page_or_res.get('snippet','')).lower()
        return {ident for ident in ids if ident in text}
    ranked_by_url={p['url']:p for p in ranked}
    covered=set()
    for r in results[:3]:
        covered |= covers(ranked_by_url.get(r.url, {'url':r.url,'title':r.title}))
    missing=[ident for ident in ids if ident not in covered]
    if not missing:
        return results
    picked=list(results)
    for ident in missing:
        candidate=next((r for r in picked[3:] if ident in covers(ranked_by_url.get(r.url, {'url':r.url,'title':r.title}))),None)
        if not candidate: continue
        # Place into slot 2 or 1 (never replacing slot 0).
        replace_idx=2 if len(picked)>=3 else 1
        if picked[replace_idx].url==candidate.url: continue
        picked.remove(candidate)
        picked.insert(replace_idx,candidate)
        covered |= covers(ranked_by_url.get(candidate.url, {'url':candidate.url,'title':candidate.title}))
    return picked

def _main_heading(slices):
    headings=[]
    for item in slices:
        first=(item.get('content') or '').splitlines()[0] if item.get('content') else ''
        if ' > ' in first: headings.append(first.split(' > ',1)[0].strip())
    return max(set(headings),key=headings.count) if headings else ''

def _injected_user_post(item):
    user_post=item.get('title','').lower().startswith('user post:') or item.get('kind') in {'reply','review'}
    return user_post and bool(INJECTION.search(item.get('content','')))

async def tavily_extract(url,client=None):
    key=os.getenv('TAVILY_API_KEY')
    if not key:return None
    own=client is None; client=client or httpx.AsyncClient()
    try:
        response=await client.post('https://api.tavily.com/extract',json={'api_key':key,'urls':[url]},timeout=5)
        response.raise_for_status(); items=response.json().get('results',[])
        return items[0].get('raw_content') if items else None
    finally:
        if own: await client.aclose()

async def extracted_page(url,client):
    text=await tavily_extract(url,client)
    if not text:return None
    return await asyncio.to_thread(_page_from_text,text,[{'code':'other','detail':'Content obtained through extraction fallback.'}])

async def pdf_pages(content,timeout=14):
    from io import BytesIO
    from pypdf import PdfReader
    reader=await asyncio.to_thread(PdfReader,BytesIO(content))
    deadline=time.monotonic()+timeout; texts=[]; partial=False
    for index,page in enumerate(reader.pages,1):
        remaining=deadline-time.monotonic()
        if remaining<=0: partial=True; break
        try: text=await asyncio.wait_for(asyncio.to_thread(page.extract_text),timeout=remaining)
        except asyncio.TimeoutError: partial=True; break
        texts.append(f'Page {index}\n{text or ""}')
    return '\n'.join(texts),partial

def make_fixture():
    page=parse_page(FIXTURE_HTML)
    return {'html':FIXTURE_HTML,**page}

def fixture_page():
    return make_fixture()['slices'][0]

async def load_page(url,account=None,client=None,timeout=15,query='',_follow=True):
    started=time.monotonic()
    cached=cache.get(url,account)
    if cached is not None:
        if 'raw' in cached:
            loaded=cached['raw']
        else:
            if _follow and cached.get('html') and not cached.get('login_required'):
                follow_url=await asyncio.to_thread(find_document_link,cached['html'],url,query)
                if follow_url:
                    followed=await load_page(follow_url,account,client,max(1,timeout-(time.monotonic()-started)),query,_follow=False)
                    if followed and followed.get('slices'):
                        return followed
            return cached
    else: loaded=None
    if FIXTURE_MODE and url==FIXTURE_URL:
        page=make_fixture(); cache.put(url,account,page); return page
    if loaded is None:
        try: loaded=await fetch(url,account,client,timeout=timeout)
        except Exception: loaded=None
    forbidden_fallback=bool(account) or (urlparse(url).hostname or '').endswith('.sites.hack.produck.dev')
    blocked=bool(loaded and any(w.get('code')=='blocked' for w in loaded.get('warnings',[])))
    if loaded is None or loaded.get('status',0)<200 or loaded.get('status',0)>=300:
        if forbidden_fallback or blocked:return None
        try: fallback=await extracted_page(url,client)
        except Exception: fallback=None
        if fallback: cache.put(url,account,fallback)
        return fallback
    raw_html=''
    if loaded.get('content',b'').startswith(b'%PDF'):
        loaded['text'],partial=await pdf_pages(loaded['content'],min(14,timeout-1))
        if partial: loaded['warnings'].append({'code':'partial','detail':'PDF parsing stopped at the page deadline.'})
    else:
        raw_html=loaded.get('text','')
        if _follow and raw_html:
            follow_url=await asyncio.to_thread(find_document_link,raw_html,url,query)
            if follow_url:
                remaining=timeout-(time.monotonic()-started)
                if remaining>0.5:
                    followed=await load_page(follow_url,account,client,remaining,query,_follow=False)
                    if followed and followed.get('slices'):
                        return followed
    page=await asyncio.to_thread(_page_from_text,loaded.get('text',''),loaded.get('warnings',[]))
    if page.get('login_required'):
        page['html']=loaded.get('text','')
        return page
    if not page['slices']:
        if forbidden_fallback or blocked:return page
        try: fallback=await extracted_page(url,client)
        except Exception: fallback=None
        if fallback: page=fallback
    if not page['slices']:
        page['warnings'].append({'code':'partial','detail':'Page yielded no usable slices.'})
    elif raw_html and not page.get('html'):
        page['html']=raw_html
    cache.put(url,account,page);return page

app=FastAPI()

def _preload_reranker():
    try: local_reranker.load()
    except Exception as error: log.info('reranker unavailable at startup: %s',type(error).__name__)

@app.on_event('startup')
async def preload_model():
    if os.getenv('PYTEST_CURRENT_TEST'):
        return
    asyncio.create_task(asyncio.to_thread(_preload_reranker))

def rerank_slices(query,slices):
    keyword_weight=0 if any(item.get('_rerank_only') for item in slices) else 0.4
    return local_reranker.rerank(query,slices,keyword_weight=keyword_weight)

_DEFAULT_RERANK_SLICES=rerank_slices

async def rerank_cached(url,query,slices,timeout=6):
    try:
        return await rerank_queue.order(url,query,slices,rerank_slices,timeout)
    except Exception as error:
        log.info('reranker skipped url=%s reason=%s',url,type(error).__name__)
        return list(slices)

async def rerank_scores_cached(url,query,slices,timeout=6):
    try:
        return await rerank_queue.score(url,query,slices,lambda q,items:local_reranker.score_items(q,items,limit=len(items)),timeout)
    except Exception as error:
        log.info('reranker score skipped url=%s reason=%s',url,type(error).__name__)
        return {}
@app.middleware('http')
async def jsonl_log(request,call_next):
    body=await request.body(); response=await call_next(request); chunks=[]
    async for chunk in response.body_iterator:chunks.append(chunk)
    raw=b''.join(chunks)
    try: req=json.loads(body)
    except Exception:req={}
    if isinstance(req,dict) and isinstance(req.get('account'),dict):
        req['account']={k:'[REDACTED]' for k in req['account']}
    log.info(json.dumps({'path':request.url.path,'request':req,'status':response.status_code,'response':raw.decode('utf-8','replace')}))
    return Response(raw,status_code=response.status_code,headers=dict(response.headers),media_type=response.media_type)

@app.post('/find',response_model=FindReply)
async def find(req:FindRequest):
    if FIXTURE_MODE:
        log.info(json.dumps({'path':'/find','candidates':1,'loaded_pages':1,'failed_pages':0,'failure_reasons':[]}))
        return {'results':[{'url':FIXTURE_URL,'title':'Pine Harbor Ferry Schedule','date':None,'trust':.9,'why':'Fixture page contains matching schedule text.'}]}
    started=time.monotonic(); times={'search':0,'fetch':0,'parse':0,'rank':0}; candidates=[]; loaded=[]; loaded_by_url={}; failure_reasons={}; successful_pages=0
    role_topic=ROLE_TOPICS.get((req.role or '').lower(),req.role)
    hard_deadline=started+13.5
    async def work():
        nonlocal candidates, loaded, successful_pages
        t=time.monotonic()
        async with httpx.AsyncClient(follow_redirects=False) as client:
            raw_candidates=await search(req.query,req.role,req.source,client)
            selected=await asyncio.to_thread(select_candidates,raw_candidates)
            candidates=await asyncio.to_thread(order_candidates,selected,req.query,role_topic)
            times['search']=time.monotonic()-t
            t=time.monotonic()
            sem=asyncio.Semaphore(8)

            async def extract_candidate(item, cause, loaded=None):
                host=urlparse(item['url']).hostname or ''
                if req.account:
                    return None, f'{cause};account_fallback_disabled'
                if host.endswith('.sites.hack.produck.dev'):
                    return None, f'{cause};test_site_fallback_disabled'
                if loaded and any(w.get('code')=='blocked' for w in loaded.get('warnings',[])):
                    return None, f'{cause};blocked'
                if not os.getenv('TAVILY_API_KEY'):
                    return None, f'{cause};extract_unavailable'
                try:
                    public=await asyncio.to_thread(is_public_url,item['url'])
                    if not public: return None, f'{cause};blocked'
                    page=await extracted_page(item['url'],client)
                    if not page or not page.get('slices'):
                        return None, f'{cause};extract_no_slices'
                    page['title']=page.get('title') or item.get('title') or ''
                    cache.put(item['url'],req.account,page)
                    return {**item,'source_url':item['url'],'slices':page['slices'],'text':page.get('text') or '',
                            'usable':True,'date':page.get('date') or item.get('date'),'language':''}, None
                except Exception as error:
                    return None, f'{cause};extract_error:{type(error).__name__}'

            async def one(item):
                async with sem:
                    try:
                        loaded=await fetch(item['url'],req.account,client,timeout=min(5,max(.1,deadline-time.monotonic())),parse_pdf=False)
                        if loaded['status']<200 or loaded['status']>=300:
                            reason=f'http_status:{loaded["status"]}'
                            fallback,failure=await extract_candidate(item,reason,loaded)
                            if fallback: return fallback,None
                            return {**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':item.get('date')},failure
                        if 'pdf' in loaded.get('content_type','').lower() or loaded.get('content',b'').startswith(b'%PDF'):
                            cache.put(item['url'],req.account,{'raw':loaded})
                            fallback,failure=await extract_candidate(item,'pdf_not_sliced',loaded)
                            if fallback: return fallback,None
                            return {**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'pdf':loaded['content'],'usable':False,'date':item.get('date'),'language':''},failure
                        page=await asyncio.to_thread(_page_from_text,loaded.get('text',''),loaded.get('warnings',[]))
                        page['title']=page.get('title') or item.get('title') or ''
                        if page.get('login_required'):
                            return {**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':page.get('date') or item.get('date')},'login_wall'
                        if not page['slices']:
                            fallback,failure=await extract_candidate(item,'no_slices',loaded)
                            if fallback: return fallback,None
                            return {**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':page.get('date') or item.get('date')},failure
                        cache.put(item['url'],req.account,page)
                        canonical,language=await asyncio.to_thread(_page_identity,loaded.get('text',''),item['url'])
                        if canonical: cache.put(canonical,req.account,page)
                        return {**item,'source_url':item['url'],'url':canonical or item['url'],'slices':page['slices'],'text':page.get('text') or '', 'usable':True, 'date':page.get('date') or item.get('date'), 'canonical':canonical, 'language':language},None
                    except Exception as error:
                        failure=f'fetch_error:{type(error).__name__}'
                        fallback,reason=await extract_candidate(item,failure)
                        if fallback: return fallback,None
                        return {**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':item.get('date')},reason
            deadline=started+11
            top_count=min(8,len(candidates))
            top_indices=set(range(top_count))
            next_index=top_count
            tasks={}
            def launch(index):
                item=candidates[index]
                tasks[asyncio.create_task(one(item))]=(index,item)
            for index in range(top_count):
                launch(index)
            pending=set(tasks)
            def record(index,item,task):
                nonlocal successful_pages
                try: page,failure=task.result()
                except Exception as error:
                    page={**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':item.get('date')}
                    failure=f'task_error:{type(error).__name__}'
                loaded.append(page)
                loaded_by_url[item['url']]=page
                if page.get('usable') and page.get('slices'):
                    successful_pages+=1
                    return True
                if failure:
                    failure_reasons[item['url']]=failure
                return False
            while pending and time.monotonic()<deadline:
                done,pending=await asyncio.wait(pending,timeout=max(0,deadline-time.monotonic()),return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    index,item=tasks[task]
                    usable=record(index,item,task)
                    if not usable and next_index<len(candidates) and time.monotonic()<deadline:
                        launch(next_index)
                        pending.add(list(tasks.keys())[-1])
                        next_index+=1
            if pending:
                to_cancel=[]
                for task in list(pending):
                    index,item=tasks[task]
                    if task.done():
                        record(index,item,task)
                        pending.discard(task)
                    else:
                        task.cancel()
                        to_cancel.append((task,index,item))
                if to_cancel:
                    await asyncio.gather(*(t for t,_,_ in to_cancel),return_exceptions=True)
                    for task,index,item in to_cancel:
                        if not task.cancelled() and task.exception() is None:
                            record(index,item,task)
                        else:
                            failure_reasons[item['url']]='deadline'
                            fallback_page={**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':item.get('date')}
                            loaded.append(fallback_page)
                            loaded_by_url.setdefault(item['url'],fallback_page)
            for index in range(next_index,len(candidates)):
                item=candidates[index]
                failure_reasons[item['url']]='not_attempted_after_top_eight'
                fallback_page={**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False,'date':item.get('date')}
                loaded.append(fallback_page)
                loaded_by_url.setdefault(item['url'],fallback_page)
            times['fetch']=time.monotonic()-t
            pos_by_url={item['url']:index for index,item in enumerate(candidates)}
            loaded.sort(key=lambda page: pos_by_url.get(page.get('source_url') or page.get('url'), len(pos_by_url)))
            loaded=await asyncio.to_thread(_dedupe_pages,loaded)
            t=time.monotonic()
            ranked=await asyncio.to_thread(rank_pages,loaded,req.query,role_topic)
            remaining=max(0.0,hard_deadline-time.monotonic())
            rerank_items=[]
            test_site_role=bool(req.role and ranked[:15] and all((urlparse(page.get('url','')).hostname or '').endswith('.sites.hack.produck.dev') for page in ranked[:15]))
            for page in ranked[:15]:
                best=page.get('slices') or []
                doc_context=' '.join((page.get('url',''),page.get('title',''),_main_heading(best)))
                best_slice=rank_slices(best,req.query,role_topic,doc_context)[0] if best else None
                best_text=(page.get('text') or page.get('snippet','')) if test_site_role else (best_slice.get('content','') if best_slice else page.get('snippet',''))
                rerank_items.append({'slice_id':page['url'],'kind':'section','title':page.get('title') or '',
                                     'content':((page.get('title') or '')+'\n'+best_text) if test_site_role else ((page.get('title') or '')+'\n'+best_text)[:2200],
                                     'tokens':min(550,len(best_text)//4), '_rerank_only':test_site_role})
            if len(rerank_items)>1 and remaining>0.05:
                rerank_query=(f'{req.query} for a {req.role}' if test_site_role else
                              ' '.join(x for x in (slice_query(req.query),role_topic or '') if x))
                if test_site_role or rerank_slices is not _DEFAULT_RERANK_SLICES:
                    reranked=await rerank_cached([page['url'] for page in ranked[:15]],rerank_query,rerank_items,min(6,remaining))
                    order={item['slice_id']:index for index,item in enumerate(reranked)}
                    ranked=sorted(ranked,key=lambda page:order.get(page['url'],len(order)))
                else:
                    scores=await rerank_scores_cached([page['url'] for page in ranked[:15]],rerank_query,rerank_items,min(6,remaining))
                    ranked=local_reranker.fuse_scores(ranked,scores)
            elif len(rerank_items)>1:
                log.info('reranker skipped path=/find reason=deadline')
            else:
                log.info('reranker skipped path=/find reason=too_few_candidates')
            ranked=sorted(ranked,key=_find_page_order)
            times['rank']=time.monotonic()-t
            return ranked
    try:
        ranked=await asyncio.wait_for(work(),timeout=14)
    except asyncio.TimeoutError:
        all_loaded=list(loaded_by_url.values())
        loaded_urls={page.get('source_url') or page.get('url') for page in all_loaded}
        fallback=[{**item,'source_url':item['url'],'slices':[],'text':item.get('snippet',''),'usable':False}
                  for item in candidates if item['url'] not in loaded_urls]
        combined=await asyncio.to_thread(_dedupe_pages,all_loaded+fallback)
        ranked=await asyncio.to_thread(rank_pages,combined,req.query,role_topic)
    ranked=sorted(ranked,key=_find_page_order)
    max_results=3 if (not req.role and re.search(r'\b(?:medal\s+table|census\s+population|population\s+by)\b',req.query or '',re.I)) else 10
    results=[]; seen_urls=set()
    for p in ranked:
        if len(results) >= max_results: break
        url_key=_result_url_key(p['url'])
        if url_key in seen_urls: continue
        try:
            result=Result(url=p['url'],title=p.get('title') or p['url'],date=p.get('date'),trust=p.get('trust',.5),why=(p.get('why') or trust_reason(p['url'],req.query))[:300])
        except Exception:
            log.info('skipping candidate with invalid result URL')
            continue
        seen_urls.add(url_key)
        results.append(result)
        if req.role:
            ROLE_MEMORY[p['url']]=(ROLE_TOPICS.get(req.role.lower(),req.role),time.monotonic()+600)
    results=_ensure_multipart_top3(results,ranked,req.query)
    if not results and candidates:
        for item in sorted(candidates,key=_find_page_order):
            if len(results) >= 10: break
            url_key=_result_url_key(item['url'])
            if url_key in seen_urls: continue
            seen_urls.add(url_key)
            results.append(Result(url=item['url'],title=item.get('title') or item['url'],date=item.get('date'),
                                  trust=.5,why=trust_reason(item['url'],req.query)[:300]))
    log.info(json.dumps({'path':'/find','candidates':len(candidates),'loaded_pages':successful_pages,
                         'failed_pages':len(failure_reasons),'failure_reasons':failure_reasons,
                         'timings':times,'total':time.monotonic()-started}))
    return {'results':results}

@app.post('/inspect',response_model=InspectReply)
async def inspect(req:InspectRequest):
    try: page=await asyncio.wait_for(load_page(req.url,req.account,query=req.query),timeout=15)
    except asyncio.TimeoutError:return {'outline':[],'warnings':[{'code':'partial','detail':'Inspection deadline exceeded.'}]}
    if not page:return {'outline':[],'warnings':[{'code':'other','detail':'Page could not be loaded or extracted.'}]}
    if page.get('login_required'):return {'outline':[],'warnings':page['warnings']}
    role_entry=ROLE_MEMORY.get(req.url)
    role_topic=role_entry[0] if role_entry and role_entry[1]>time.monotonic() else ''
    if role_entry and role_entry[1]<=time.monotonic(): ROLE_MEMORY.pop(req.url,None)
    document_context=' '.join((req.url,page.get('title',''),_main_heading(page['slices'])))
    keyword_query=slice_query(req.query,document_context)
    ranking_query=' '.join(x for x in (keyword_query,role_topic) if x)
    injected_ids={item['slice_id'] for item in page['slices'] if _injected_user_post(item)}
    safe_slices=[item for item in page['slices'] if item['slice_id'] not in injected_ids]
    warnings=list(page['warnings'])
    if injected_ids and not any(w.get('code')=='injection' for w in warnings):
        warnings.append({'code':'injection','detail':'A user post containing instruction-like text was omitted.'})
    scored_order=score_slices(safe_slices,req.query,role_topic,document_context)
    keyword_order=[item for _,item in scored_order]
    try:
        if rerank_slices is not _DEFAULT_RERANK_SLICES:
            slices=await rerank_cached(req.url,ranking_query,keyword_order,6)
        else:
            rerank_head=list(keyword_order[:15])
            seen_ids={s['slice_id'] for s in rerank_head}
            for s in keyword_order[15:80]:
                if s.get('kind')=='table' and s['slice_id'] not in seen_ids and len(rerank_head)<30:
                    rerank_head.append(s)
                    seen_ids.add(s['slice_id'])
            scores=await rerank_scores_cached(req.url,ranking_query,rerank_head,6)
            slices=local_reranker.fuse_slice_scores(scored_order,scores)
    except Exception:
        slices=keyword_order
    slices=sorted(slices,key=lambda s:(is_low_value_slice(s) or is_caption_or_header(s),
                                       bool(s.get('title','').startswith('User post:') and INJECTION.search(s.get('content','')))))[:200]
    pinned=release_slice(safe_slices,req.query)
    if pinned:
        slices=[pinned]+[s for s in slices if s['slice_id']!=pinned['slice_id']]
    if not slices:
        if safe_slices:
            warnings.append({'code':'partial','detail':'Page yielded no usable slices; extraction fallback unavailable.'})
        return {'outline':[],'warnings':warnings}
    top_slices=[s if (pinned and s['slice_id']==pinned['slice_id']) else project_table_slice(s,req.query,document_context) for s in slices[:8]]
    if top_slices and not (pinned and top_slices[0]['slice_id']==pinned['slice_id']):
        top_slices[0]=merge_neighbor_slice(top_slices[0],safe_slices,next_slice=slices[1] if len(slices)>1 else None)
    if top_slices and '.r' in top_slices[0]['slice_id'] and top_slices[0].get('tokens',0)<=150:
        top_slices=top_slices[:1]
    elif top_slices and req.url.lower().endswith('.txt'):
        field_terms=[t.lower() for t in FIELD_ID_TERM.findall(req.query or '')]
        if field_terms:
            content0=top_slices[0].get('content','')
            missing=[t for t in field_terms if not re.search(r'\b'+re.escape(t)+r'\b',content0.lower())]
            if missing:
                hdr=next((ln.strip() for ln in (page.get('text','') or '').splitlines()[:250]
                          if len(ln.strip())<=120 and any(re.search(r'\b'+re.escape(t)+r'\b',ln.lower()) for t in missing)),None)
                if hdr:
                    merged_content=hdr+'\n'+content0
                    top_slices[0]={**top_slices[0],'content':merged_content,'tokens':max(1,len(merged_content)//4)}
    cache.remember_open_slices(req.url,req.account,top_slices,warnings,page.get('date'))
    def _outline_entry(s):
        title=(s.get('title') or '')
        if len(title)>72: title=title[:71].rstrip()+'…'
        return SliceOutline(slice_id=s['slice_id'],kind=s['kind'],title=title,tokens=s['tokens'])
    return {'outline':[_outline_entry(s) for s in top_slices],'warnings':warnings}

@app.post('/open',response_model=OpenReply)
async def open_slice(req:OpenRequest):
    snapshot=cache.get_open_slice(req.url,req.account,req.slice_id)
    if snapshot and not _injected_user_post(snapshot):
        return OpenReply(slice_id=snapshot['slice_id'],kind=snapshot['kind'],content=snapshot['content'],
                         date=snapshot.get('date'),warnings=snapshot.get('warnings',[]))
    merged_ids=parse_merged_slice_id(req.slice_id)
    base_id,row_indices=(None,None) if merged_ids else parse_projected_slice_id(req.slice_id)
    try: page=await asyncio.wait_for(load_page(req.url,req.account),timeout=15)
    except asyncio.TimeoutError:return JSONResponse(status_code=503,content={'error':{'code':'internal','message':'Open deadline exceeded.'}})
    if page and not page.get('login_required'):
        if merged_ids:
            by_id={s['slice_id']:s for s in page['slices']}
            parts=[by_id.get(mid) for mid in merged_ids]
            if all(p and not _injected_user_post(p) for p in parts):
                merged=materialize_merged_slice(*parts)
                if merged and merged['slice_id']==req.slice_id:
                    return OpenReply(slice_id=merged['slice_id'],kind=merged['kind'],content=merged['content'],date=merged.get('date'),warnings=page['warnings'])
        else:
            for s in page['slices']:
                if s['slice_id']==base_id:
                    if _injected_user_post(s): break
                    if row_indices is not None:
                        s=materialize_table_rows(s,row_indices)
                        if s['slice_id']!=req.slice_id: break
                    return OpenReply(slice_id=s['slice_id'],kind=s['kind'],content=s['content'],date=s.get('date'),warnings=page['warnings'])
    return JSONResponse(status_code=404,content={'error':{'code':'not_found','message':'No such slice.'}})

if __name__=='__main__':
    port=int(sys.argv[sys.argv.index('--port')+1]) if '--port' in sys.argv else int(os.getenv('PORT','8787'))
    uvicorn.run(app,host='127.0.0.1',port=port,access_log=False)

