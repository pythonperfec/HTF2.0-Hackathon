import asyncio
import json
from types import SimpleNamespace

import fetch
import search

class FakeClient:
    def __init__(self, response): self.response=response; self.calls=[]
    async def get(self,*a,**kw): self.calls.append((a,kw)); return self.response
    async def post(self,*a,**kw): self.calls.append((a,kw)); return self.response

def test_site_search_html_and_role_merge():
    html='<ol><li><a href="/a">Official</a><time datetime="2025-01-02"></time><small>x</small><p>snippet</p></li></ol>'
    response=SimpleNamespace(text=html,url='https://site.test/search?q=x',headers={'content-type':'text/html'},status_code=200,raise_for_status=lambda:None)
    c=FakeClient(response)
    items=asyncio.run(search.site_search('https://site.test/search','x',c))
    assert items[0]['url']=='https://site.test/a' and items[0]['date']=='2025-01-02'

def test_tavily_basic_limits_and_disk_cache(tmp_path,monkeypatch):
    monkeypatch.setattr(search,'CACHE_PATH',tmp_path/'cache.json'); monkeypatch.setenv('TAVILY_API_KEY','mock')
    response=SimpleNamespace(json=lambda:{'results':[{'url':'https://a.test'}]},raise_for_status=lambda:None)
    c=FakeClient(response)
    result=asyncio.run(search.tavily('words',client=c))
    assert result and c.calls[0][1]['timeout']==5 and c.calls[0][1]['json']['max_results']==10
    assert (tmp_path/'cache.json').exists()
    assert search.TTL_SECONDS == 7*24*60*60

def test_fetch_blocks_private_and_cookie_scoping(monkeypatch):
    monkeypatch.setattr(fetch,'is_public_url',lambda u: u.startswith('https://public.test'))
    response=SimpleNamespace(is_redirect=False,content=b'ok',encoding='utf-8',status_code=200,url='https://public.test/a')
    c=FakeClient(response)
    account={'login_url':'https://public.test/login','cookie':'sid=secret'}
    result=asyncio.run(fetch.fetch('https://public.test/a',account,c))
    assert result['text']=='ok' and c.calls[0][1]['headers']['Cookie']=='sid=secret'
    blocked=asyncio.run(fetch.fetch('http://127.0.0.1/',account,c))
    assert blocked['warnings'][0]['code']=='blocked'
