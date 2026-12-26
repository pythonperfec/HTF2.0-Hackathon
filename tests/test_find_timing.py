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
    assert time.monotonic()-start<6 and len(out['results'])==8

def test_never_responding_page_does_not_delay_find_12s(monkeypatch):
    async def fake_search(*a): return [{'url':'https://slow.test','title':'t','snippet':'fallback topic'}]
    async def fake_fetch(*a,**kw): await asyncio.sleep(30)
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'FIXTURE_MODE',False)
    start=time.monotonic(); out=asyncio.run(server.find(request()))
    assert time.monotonic()-start<12 and len(out['results'])==1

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

