import asyncio
import threading
import server
from fastapi.testclient import TestClient

client=TestClient(server.app)

def test_outline_ids_open_for_html_pdf_and_extract_warm_and_cold(monkeypatch):
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        if url.endswith('/pdf'): return {'status':200,'url':url,'text':'','content':b'%PDF mocked','content_type':'application/pdf','warnings':[]}
        if url.endswith('/extract'): return {'status':200,'url':url,'text':'','content':b'','content_type':'text/html','warnings':[]}
        return {'status':200,'url':url,'text':'<h2>Alpha</h2><p>alpha ordinary.</p><h2>Zulu</h2><p>zulu target phrase.</p>','content':b'x','content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def parse_pdf_stub(content,timeout=14): return '<h2>Alpha</h2><p>alpha ordinary.</p><h2>Zulu</h2><p>zulu target phrase.</p>',False
    async def extract_stub(url,client=None): return '<h2>Alpha</h2><p>alpha ordinary.</p><h2>Zulu</h2><p>zulu target phrase.</p>'
    monkeypatch.setattr(server,'pdf_pages',parse_pdf_stub)
    monkeypatch.setattr(server,'tavily_extract',extract_stub)
    urls=['https://sample.test/html','https://sample.test/pdf','https://sample.test/extract']
    for url in urls:
        for cold in (False,True):
            if cold: server.cache.clear()
            outline=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'zulu target'}).json()['outline']
            assert outline
            for item in outline:
                opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':item['slice_id']})
                assert opened.status_code==200, (url,item,opened.text)

def test_find_loaded_page_is_reused_by_inspect(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    calls=[]
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        calls.append(url)
        return {'status':200,'url':url,'text':'<h1>Title</h1><p>Body topic.</p>','content':b'html','content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    async def fake_search(*a): return [{'url':'https://once.test/page','title':'Title','snippet':'Body'}]
    monkeypatch.setattr(server,'search',fake_search)
    client.post('/find',json={'contract':'agent-search/1','query':'topic','role':None,'freshness':None})
    client.post('/inspect',json={'contract':'agent-search/1','url':'https://once.test/page','query':'topic'})
    assert calls==['https://once.test/page']

def test_article_container_is_split_and_under_550_tokens():
    from slice import slice_page
    html='<article><h2>Heading</h2>'+''.join('<p>'+('word '*600)+'</p>' for _ in range(3))+'</article>'
    slices,_=slice_page(html)
    assert slices and all(s['kind']!='reply' and s['tokens']<=550 for s in slices)

def test_pdf_partial_parsing_returns_available_slices(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False): return {'status':200,'url':url,'text':'','content':b'%PDF fake','content_type':'application/pdf','warnings':[]}
    async def partial_pdf(content,timeout=14): return '<h2>Available page</h2><p>parsed before timeout</p>',True
    monkeypatch.setattr(server,'fetch',fake_fetch); monkeypatch.setattr(server,'pdf_pages',partial_pdf)
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://partial.test/report','query':'parsed'})
    body=response.json()
    assert response.status_code==200 and body['outline']
    assert any(w['code']=='partial' for w in body['warnings'])

def test_inspect_uses_heading_path_and_skips_navigation(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':url,'text':'<nav><a>Home</a><a>Topics</a></nav><h1>Report</h1><h2>Finance</h2><p>Revenue totals. '+('General finance details. ' * 120)+'</p><h2>Security</h2><p>Encryption details.</p>','content':b'html','content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda query,slices:slices)
    r=client.post('/inspect',json={'contract':'agent-search/1','url':'https://rank.test','query':'encryption security'})
    assert r.json()['outline'][0]['title'].startswith('Security')

def test_script_style_removal_does_not_warn():
    page=server._page_from_text('<style>body{display:none}</style><script>ignored()</script><p>visible</p>')
    assert not page['warnings']

def test_inspect_uses_mocked_reranker_in_worker(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    html='<h2>Alpha</h2><p>'+('alpha details. ' * 150)+'</p><h2>Beta</h2><p>beta details.</p>'
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    seen=[]
    def fake_rerank(query,slices):
        seen.append((query,threading.get_ident()))
        return list(reversed(slices))
    monkeypatch.setattr(server,'rerank_slices',fake_rerank)
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://rerank.test/page','query':'beta'})
    assert response.status_code==200 and seen and seen[0][0]=='beta'
    assert seen[0][1]!=threading.get_ident()

def test_inspect_keeps_keyword_order_when_reranker_fails(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    html='<h2>First</h2><p>target appears here.</p><h2>Second</h2><p>other text.</p>'
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda *args: (_ for _ in ()).throw(RuntimeError('offline')))
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://rerank-fail.test/page','query':'target'})
    assert response.status_code==200 and response.json()['outline'][0]['title'].startswith('First')

def test_find_role_topic_is_remembered_for_inspect_and_kind_is_allowed(monkeypatch):
    server.cache.clear(); server.ROLE_MEMORY.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    html='<main><h2>Plans</h2><p>'+('Marketing overview. ' * 140)+'</p><h2>Runtime Limits</h2><p>Engineering runtime quotas and memory limits.</p><div class="reply"><p>People say limits.</p></div></main>'
    async def fake_search(*args): return [{'url':'https://role.test/page','title':'Plans','snippet':'plans'}]
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'search',fake_search); monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda query,slices:slices)
    client.post('/find',json={'contract':'agent-search/1','query':'product plans','role':'engineering','freshness':None})
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://role.test/page','query':'product plans'})
    body=response.json()
    assert response.status_code==200 and body['outline'][0]['title'].startswith('Runtime Limits')
    assert all(x['kind'] in {'section','table','chart'} for x in body['outline'])

def test_open_returns_inspected_slice_after_page_cache_refresh(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    url='https://refresh.test/page'
    old_html='<h2>Original section</h2><p>Original version content.</p>'
    async def fake_fetch(target,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':target,'text':old_html,'content':old_html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'original'}).json()['outline'][0]
    fresh=server._page_from_text('<h2>Refreshed section</h2><p>Refreshed version content.</p>')
    server.cache.put(url,None,fresh)
    opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':inspected['slice_id']})
    assert opened.status_code==200
    assert opened.json()['slice_id']==inspected['slice_id']
    assert 'Original version content.' in opened.json()['content']

def test_inspect_fallback_network_error_returns_warning_instead_of_500(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    async def failed_fetch(*args,**kwargs): raise OSError('simulated network failure')
    async def failed_extract(*args,**kwargs): raise OSError('simulated extraction failure')
    monkeypatch.setattr(server,'fetch',failed_fetch); monkeypatch.setattr(server,'extracted_page',failed_extract)
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://offline.test/page','query':'invented topic'})
    assert response.status_code==200
    assert response.json()['outline']==[] and response.json()['warnings']
