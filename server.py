import asyncio, hashlib, json, logging, os, re, sys, time
from threading import RLock
from typing import Any
import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from models import FindReply, FindRequest, InspectReply, InspectRequest, OpenReply, OpenRequest, Result, SliceOutline
from search import search
from fetch import fetch, is_public_url
from clean import clean_html
from slice import slice_page
from rank import rank_pages, rank_slices, trust_reason
import httpx

logging.basicConfig(level=logging.INFO)
log=logging.getLogger('agent-search')
FIXTURE_MODE=os.getenv('FIXTURE_MODE','0')=='1'
FIXTURE_URL='https://pine-harbor.example/ferry'
FIXTURE_HTML='<h1>Pine Harbor Ferry Schedule</h1><h2>Weekend departures</h2><p>Saturday and Sunday: 09:00 and 14:00.</p>'
TTL=300
class Cache:
    def __init__(self): self.data={}; self.lock=RLock()
    def get(self,url,account):
        key=(url,json.dumps(account,sort_keys=True,default=str))
        with self.lock:
            item=self.data.get(key)
            if not item or item[0]<time.monotonic(): self.data.pop(key,None); return None
            return item[1]
    def put(self,url,account,value):
        with self.lock: self.data[(url,json.dumps(account,sort_keys=True,default=str))]=(time.monotonic()+TTL,value)
    def clear(self):
        with self.lock:self.data.clear()
cache=Cache()

def _page_from_text(text,warnings=None):
    slices,parsed_warnings=slice_page(text)
    visible_markup=re.sub(r'<(script|style)\b.*?</\1\s*>','',text,flags=re.I|re.S).lower()
    hidden_markup=any(mark in visible_markup for mark in (' aria-hidden=', ' hidden=', ' hidden>', 'style="display:none','style="visibility:hidden','style="opacity:0'))
    if not hidden_markup:
        parsed_warnings=[w for w in parsed_warnings if w.get('detail')!='Hidden or non-content markup removed.']
    return {'html':text,'slices':slices,'warnings':list(warnings or [])+parsed_warnings}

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
    slices,warnings=slice_page(FIXTURE_HTML)
    return {'html':FIXTURE_HTML,'slices':slices,'warnings':warnings}

def fixture_page():
    return make_fixture()['slices'][0]

async def load_page(url,account=None,client=None,timeout=15):
    cached=cache.get(url,account)
    if cached is not None:
        if 'raw' in cached:
            loaded=cached['raw']
        else:return cached
    else: loaded=None
    if FIXTURE_MODE and url==FIXTURE_URL:
        page=make_fixture(); cache.put(url,account,page); return page
    if loaded is None: loaded=await fetch(url,account,client,timeout=timeout)
    if loaded['status']<200 or loaded['status']>=400:return None
    if loaded.get('content',b'').startswith(b'%PDF'):
        loaded['text'],partial=await pdf_pages(loaded['content'],min(14,timeout-1))
        if partial: loaded['warnings'].append({'code':'partial','detail':'PDF parsing stopped at the page deadline.'})
    cleaned=await asyncio.to_thread(clean_html,loaded['text'])
    if cleaned['login_required']: return {'html':loaded['text'],'slices':[],'warnings':cleaned['warnings'],'login_required':True}
    page=await asyncio.to_thread(_page_from_text,loaded['text'],loaded.get('warnings',[]))
    if not page['slices']:
        try:
            extracted=await tavily_extract(url,client)
            if extracted: page=await asyncio.to_thread(_page_from_text,extracted,[{'code':'other','detail':'Content obtained through extraction fallback.'}])
        except Exception: pass
    if not page['slices']:
        page['warnings'].append({'code':'partial','detail':'Page yielded no usable slices.'})
    cache.put(url,account,page);return page

app=FastAPI()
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
        return {'results':[{'url':FIXTURE_URL,'title':'Pine Harbor Ferry Schedule','date':None,'trust':.9,'why':'Fixture page contains matching schedule text.'}]}
    started=time.monotonic(); times={'search':0,'fetch':0,'parse':0,'rank':0}; candidates=[]
    async def work():
        t=time.monotonic()
        async with httpx.AsyncClient(follow_redirects=False) as client:
            nonlocal candidates
            candidates=await search(req.query,req.role,req.source,client)
            times['search']=time.monotonic()-t
            t=time.monotonic()
            sem=asyncio.Semaphore(10)
            async def one(item):
                async with sem:
                    try:
                        loaded=await fetch(item['url'],req.account,client,timeout=min(5,max(.1,deadline-time.monotonic())),parse_pdf=False)
                        if loaded['status']<200 or loaded['status']>=400:
                            if is_public_url(item['url']) and os.getenv('TAVILY_API_KEY'):
                                try:
                                    ext=await client.post('https://api.tavily.com/extract',json={'api_key':os.getenv('TAVILY_API_KEY'),'urls':[item['url']]},timeout=2)
                                    ext.raise_for_status(); chunks=ext.json().get('results',[])
                                    if chunks:return {**item,'text':chunks[0].get('raw_content',item.get('snippet',''))[:100000],'fallback':True}
                                except Exception:pass
                            return {**item,'text':item.get('snippet','')}
                        if 'pdf' in loaded.get('content_type','').lower() or loaded.get('content',b'').startswith(b'%PDF'):
                            cache.put(item['url'],req.account,{'raw':loaded})
                            return {**item,'text':item.get('snippet',''),'pdf':loaded['content']}
                        page=await asyncio.to_thread(_page_from_text,loaded['text'],loaded.get('warnings',[]))
                        cache.put(item['url'],req.account,page)
                        return {**item,'text':loaded['text'][:100000],'usable':bool(page['slices'])}
                    except Exception:
                        return {**item,'text':item.get('snippet','')}
            deadline=started+11.5
            tasks=[asyncio.create_task(one(i)) for i in candidates[:10]]
            done,pending=await asyncio.wait(tasks,timeout=max(0,deadline-time.monotonic()))
            loaded=[t.result() for t in done if not t.cancelled()]
            for task in pending: task.cancel()
            times['fetch']=time.monotonic()-t
            for item in candidates[:10]:
                if not any(p.get('url')==item.get('url') for p in loaded): loaded.append({**item,'text':item.get('snippet','')})
            t=time.monotonic()
            ranked=await asyncio.to_thread(rank_pages,loaded,req.query,req.role)
            times['rank']=time.monotonic()-t
            return ranked
    try:
        ranked=await asyncio.wait_for(work(),timeout=11.5)
    except asyncio.TimeoutError:
        ranked=rank_pages([{**item,'text':item.get('snippet','')} for item in candidates],req.query,req.role)
    results=[]
    for p in ranked[:10]:
        why=trust_reason(p['url'])
        results.append(Result(url=p['url'],title=p.get('title') or p['url'],date=p.get('date'),trust=p.get('trust',.5),why=why[:300]))
    log.info(json.dumps({'path':'/find','timings':times,'total':time.monotonic()-started}))
    return {'results':results}

@app.post('/inspect',response_model=InspectReply)
async def inspect(req:InspectRequest):
    try: page=await asyncio.wait_for(load_page(req.url,req.account),timeout=15)
    except asyncio.TimeoutError:return {'outline':[],'warnings':[{'code':'partial','detail':'Inspection deadline exceeded.'}]}
    if not page:return {'outline':[],'warnings':[{'code':'other','detail':'Page could not be loaded or extracted.'}]}
    if page.get('login_required'):return {'outline':[],'warnings':page['warnings']}
    slices=rank_slices(page['slices'],req.query)[:25]
    if not slices:
        key=os.getenv('TAVILY_API_KEY')
        if key:
            try:
                async with httpx.AsyncClient() as client:
                    ext=await client.post('https://api.tavily.com/extract',json={'api_key':key,'urls':[req.url]},timeout=5)
                    ext.raise_for_status(); items=ext.json().get('results',[])
                if items:
                    slices,_=await asyncio.to_thread(slice_page,items[0].get('raw_content',''),req.query)
                    if slices: return {'outline':[SliceOutline(**{k:s[k] for k in ('slice_id','kind','title','tokens')}) for s in slices[:25]],'warnings':[{'code':'other','detail':'Content extracted by fallback source.'}]}
            except Exception: pass
        return {'outline':[],'warnings':[{'code':'partial','detail':'Page yielded no usable slices; extraction fallback unavailable.'}]}
    return {'outline':[SliceOutline(**{k:s[k] for k in ('slice_id','kind','title','tokens')}) for s in slices[:25]],'warnings':page['warnings']}

@app.post('/open',response_model=OpenReply)
async def open_slice(req:OpenRequest):
    try: page=await asyncio.wait_for(load_page(req.url,req.account),timeout=15)
    except asyncio.TimeoutError:return JSONResponse(status_code=503,content={'error':{'code':'internal','message':'Open deadline exceeded.'}})
    if page and not page.get('login_required'):
        for s in page['slices']:
            if s['slice_id']==req.slice_id:return OpenReply(slice_id=s['slice_id'],kind=s['kind'],content=s['content'],date=s.get('date'),warnings=page['warnings'])
    return JSONResponse(status_code=404,content={'error':{'code':'not_found','message':'No such slice.'}})

if __name__=='__main__':
    port=int(sys.argv[sys.argv.index('--port')+1]) if '--port' in sys.argv else int(os.getenv('PORT','8787'))
    uvicorn.run(app,host='127.0.0.1',port=port,access_log=False)

