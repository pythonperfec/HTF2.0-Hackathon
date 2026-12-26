import asyncio
import server
from fastapi.testclient import TestClient
from slice import parse_page
import search as search_module

client=TestClient(server.app)

def test_two_hundred_paragraphs_open_last_slice(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    html='<main><h1>Long report</h1>'+''.join(f'<p>Paragraph {i}: several words of evidence.</p>' for i in range(200))+'</main>'
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':'https://long.test/report','query':'paragraph'})
    full=server.cache.get('https://long.test/report',None)['slices']
    last=full[-1]
    opened=client.post('/open',json={'contract':'agent-search/1','url':'https://long.test/report','slice_id':last['slice_id']})
    assert opened.status_code==200 and opened.json()['slice_id']==last['slice_id']

def test_plain_and_markdown_have_slices_and_table_lines():
    assert parse_page('Plain text paragraph. Another sentence.')['slices']
    md=parse_page('# Header\n\n| Item | Value |\n| --- | --- |\n| Assets | 12 |\n| Cash | 4 |')
    tables=[s for s in md['slices'] if s['kind']=='table']
    assert tables and tables[0]['content'].count('Assets | 12')==1 and tables[0]['content'].count('Cash | 4')==1
    assert len([x for x in tables[0]['content'].splitlines() if '|' in x])==3

def test_targeted_results_survive_first_ten(monkeypatch):
    calls=0
    async def fake_tavily(query,domains=None,client=None,include_answer=False):
        nonlocal calls
        calls+=1
        if calls==1:return [{'url':f'https://first.test/{i}','title':str(i)} for i in range(10)]
        return [{'url':'https://target.test/kept','title':'target','targeted':True}]
    monkeypatch.setattr(search_module,'tavily',fake_tavily)
    result=asyncio.run(search_module.search('annual report'))
    assert len(result)==11 and any(x['url']=='https://target.test/kept' for x in result)
