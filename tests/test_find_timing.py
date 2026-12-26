import asyncio
import time
import server
from models import FindRequest

def request(): return FindRequest(contract='agent-search/1',query='topic',role=None,freshness=None)

def test_eight_slow_pages_are_parallel(monkeypatch):
    async def fake_search(*a): return [{'url':f'https://public{i}.test','title':'t','snippet':'body'} for i in range(8)]
    async def fake_fetch(url,*a,**kw):
        await asyncio.sleep(3)
        value=url.rsplit('/',1)[-1]
        return {'status':200,'url':url,'text':f'body topic {value}','content':b'body','content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'FIXTURE_MODE',False)
    start=time.monotonic(); out=asyncio.run(server.find(request()))
    assert time.monotonic()-start<6 and len(out['results'])>=3

def test_three_find_calls_with_never_responding_pages_finish_under_14s(monkeypatch):
    async def fake_search(*a): return [{'url':'https://slow.test','title':'t','snippet':'fallback topic'}]
    async def fake_fetch(*a,**kw): await asyncio.sleep(30)
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def run_all(): return await asyncio.gather(*[server.find(request()) for _ in range(3)])
    start=time.monotonic(); outputs=asyncio.run(run_all())
    assert time.monotonic()-start<14 and all(len(out['results'])==1 for out in outputs)

def test_five_find_calls_succeed_concurrently(monkeypatch):
    async def fake_search(*a): return [{'url':'https://quick.test','title':'t','snippet':'topic'}]
    async def fake_fetch(url,*a,**kw):
        await asyncio.sleep(.05)
        return {'status':200,'url':url,'text':'topic','content':b'topic','content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def run_all(): return await asyncio.gather(*[server.find(request()) for _ in range(5)])
    outputs=asyncio.run(run_all())
    assert all(len(x['results'])==1 for x in outputs)

def test_find_waits_for_top_eight_and_cancels_at_budget(monkeypatch):
    started=[]; cancelled=[]
    async def fake_search(*a):
        return [{'url':f'https://cancel{i}.test','title':str(i),'snippet':f'topic fallback {i}'} for i in range(6)]
    async def fake_fetch(url,*a,**kw):
        started.append(url)
        if url.endswith(('0.test','1.test','2.test')):
            await asyncio.sleep(.02)
        else:
            try: await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.append(url)
                raise
        return {'status':200,'url':url,'text':f'topic passage {url}','content':b'topic','content_type':'text/html','warnings':[]}
    async def no_rerank(url,query,items,timeout): return items
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_cached',no_rerank); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    start=time.monotonic(); out=asyncio.run(server.find(request()))
    elapsed=time.monotonic()-start
    assert elapsed>=10.5 and elapsed<14
    assert len(started)==6 and len(out['results'])==6
    assert len(cancelled)==3

def test_timeout_ranks_loaded_pages_and_keeps_canonical_results_first(monkeypatch):
    ordered_input=[]; rank_calls=0
    async def fake_search(*a):
        return [
            {'url':'https://preferred.test/page','title':'Preferred','snippet':'preferred','canonical_priority':0},
            {'url':'https://backup.test/page','title':'Backup','snippet':'backup','canonical_priority':1},
        ]
    async def fake_fetch(url,*a,**kw):
        return {'status':200,'url':url,'text':f'loaded page {url}','content':b'loaded','content_type':'text/html','warnings':[]}
    def fake_rank(pages,query,role):
        nonlocal rank_calls
        rank_calls+=1
        if rank_calls==1: raise asyncio.TimeoutError
        ordered_input.extend(pages)
        return pages
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rank_pages',fake_rank); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    out=asyncio.run(server.find(request()))
    assert [item.url for item in out['results']]==['https://preferred.test/page','https://backup.test/page']
    assert len(ordered_input)==2
    assert all(page['usable'] is True for page in ordered_input)
    assert all('loaded page' in page['text'] for page in ordered_input)

