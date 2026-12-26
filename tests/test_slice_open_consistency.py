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


def test_slice_ranking_ignores_case_identity_and_demotes_captions_and_headers():
    from rank import rank_slices
    slices=[
        {'slice_id':'caption','kind':'section','title':'Case Caption','tokens':45,
         'content':'SUPREME COURT OF THE UNITED STATES\nNo. 21-456\nAlpha Corp, Petitioner v. Harbor State, Respondent\nAlpha Corp v. Harbor State 412 U.S. 123'},
        {'slice_id':'parties','kind':'section','title':'Parties','tokens':30,
         'content':'Petitioner: Alpha Corp\nRespondent: Harbor State\nCounsel for Petitioner: Jane Roe'},
        {'slice_id':'holding','kind':'section','title':'Majority Holding','tokens':90,
         'content':'The court established a narrow notice standard for interstate ferry permits.'},
    ]
    ranked=rank_slices(
        slices,
        'Alpha Corp v. Harbor State 412 U.S. 123 notice standard',
        document_context='https://courts.test/412-123 Alpha Corp v. Harbor State',
    )
    assert ranked[0]['slice_id']=='holding'
    assert {s['slice_id'] for s in ranked[1:]}=={'caption','parties'}


def test_low_value_sections_rank_last_in_rank_slices():
    from rank import rank_slices
    from slice import parse_page
    html='''<main>
    <nav><a href="/a">Home</a> <a href="/b">Docs</a> <a href="/c">Pricing</a></nav>
    <h2>Languages</h2><ul><li>English</li><li>Français</li><li>Deutsch</li><li>Español</li><li>Italiano</li></ul>
    <h2>Contact</h2><p>Email: info@example.test Phone: +1 555 010 2020 Suite 400</p>
    <h2>References</h2><p>Citation one. Citation two.</p>
    <h2>Resources</h2><ul><li><a href="/r1">Alpha guide</a></li><li><a href="/r2">Beta guide</a></li><li><a href="/r3">Gamma guide</a></li></ul>
    <h2>Performance</h2><p>Measured latency was 14 milliseconds across ten runs.</p>
    </main>'''
    slices=parse_page(html)['slices']
    ranked=rank_slices(slices,'performance latency guide')
    assert ranked[0]['title'].startswith('Performance')
    assert all(not s['title'].startswith(('Languages','Contact','References','Resources')) for s in ranked[:1])


def test_large_table_projects_matching_rows_verbatim_and_opens_cold(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    countries=['Aldora','Borelia','Caledra','Dornia','Elaria','Faldor','Gavria','Hestia','Ivaria','Jolara','Kalira','Lunaria']
    rows=''.join(f'<tr><td>{name}</td><td>{i+1}</td><td>{i*2}</td><td>{i*3}</td></tr>' for i,name in enumerate(countries))
    html=f'<main><h1>2026 Games</h1><table><caption>Event Totals</caption><thead><tr><th>Country</th><th>Gold</th><th>Silver</th><th>Bronze</th></tr></thead><tbody>{rows}</tbody></table></main>'
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda q,items:items)
    url='https://tables.test/games'
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'2026 Games Borelia and Kalira gold'})
    first=inspected.json()['outline'][0]
    assert first['kind']=='table'
    # Verify /open works both warm and cold (after clearing cache).
    for cold in (False,True):
        if cold: server.cache.clear()
        opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':first['slice_id']})
        assert opened.status_code==200
        body=opened.json()['content']
        assert 'Event Totals' in body and 'Country | Gold | Silver | Bronze' in body
        assert 'Borelia | 2 | 2 | 3' in body and 'Kalira | 11 | 20 | 30' in body
        assert 'Aldora' not in body and 'Lunaria' not in body


def test_large_table_keeps_full_slice_when_no_row_matches_or_financial_statement():
    from slice import parse_page, project_table_slice
    rows=''.join(f'<tr><td>Line {i}</td><td>{i*10}</td></tr>' for i in range(12))
    fin_html=f'<table><caption>Consolidated Balance Sheets</caption><thead><tr><th>Item</th><th>2025</th></tr></thead><tbody>{rows}<tr><td>Cash</td><td>999</td></tr></tbody></table>'
    fin_slice=parse_page(fin_html)['slices'][0]
    assert project_table_slice(fin_slice,'Cash 2025')['content']==fin_slice['content']
    gen_html=f'<table><caption>Measurements</caption><thead><tr><th>Sample</th><th>Value</th></tr></thead><tbody>{rows}</tbody></table>'
    gen_slice=parse_page(gen_html)['slices'][0]
    assert project_table_slice(gen_slice,'unknown metric')['content']==gen_slice['content']


def test_tabular_lookup_prefers_table_with_row_and_column_over_prose():
    from rank import rank_slices
    slices=[
        {'slice_id':'prose','kind':'section','title':'Overview','tokens':60,
         'content':'In 2025, Team Orion earned several points during the tournament season.'},
        {'slice_id':'table','kind':'table','title':'Season Results','tokens':60,
         'content':'Season Results\nTeam | Points | Wins\nTeam Orion | 42 | 14\nTeam Vega | 38 | 12'},
    ]
    ranked=rank_slices(slices,'Team Orion points per team')
    assert ranked[0]['slice_id']=='table'


def test_link_only_index_page_follows_best_same_site_link_once(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    index_url='https://docs.test/filing-index'
    doc_url='https://docs.test/docs/annual-report-2025.html'
    index_html='''<main><h1>Filing index</h1><ul>
        <li><a href="https://elsewhere.test/annual-report-2025.html">External report 2025</a></li>
        <li><a href="/docs/other-2023.html">Older filing 2023</a></li>
        <li><a href="/docs/annual-report-2025.html">Full report 2025</a></li>
    </ul></main>'''
    doc_html='<main><h1>Annual Report 2025</h1><h2>Summary</h2><p>Exact evidence paragraph inside the followed document.</p></main>'
    calls=[]
    async def fake_fetch(url,*args,**kwargs):
        calls.append(url)
        html=index_html if url==index_url else doc_html
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':index_url,'query':'annual report 2025 evidence'})
    assert inspected.status_code==200
    assert calls==[index_url,doc_url]
    first=inspected.json()['outline'][0]
    opened=client.post('/open',json={'contract':'agent-search/1','url':index_url,'slice_id':first['slice_id']})
    assert opened.status_code==200 and 'Exact evidence paragraph' in opened.json()['content']


def test_inspect_score_fusion_keeps_table_with_matching_row_and_column_above_intro_and_caption(monkeypatch):
    import rerank as rerank_module
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    intro=' '.join(['The 2026 Winter Games hosted athletes in Harbor City with many events and ceremonies.']*16)
    caption='Map of the world showing the medal achievements of each country during the 2026 Winter Games. ' * 14
    countries=['Aldora','Borelia','Caledra','Dornia','Elaria','Faldor','Gavria','Hestia','Ivaria','Jolara','Kalira','Lunaria']
    rows=''.join(f'<tr><td>{name}</td><td>{i+1}</td><td>{i*2}</td></tr>' for i,name in enumerate(countries))
    html=(f'<main><h1>2026 Winter Games medal table</h1><p>{intro}</p>'
          f'<p>{caption}</p>'
          f'<table><caption>Overall Medal Table</caption><thead><tr><th>Country</th><th>Gold</th><th>Total</th></tr></thead><tbody>{rows}</tbody></table></main>')
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    class ProsePreferringModel:
        def rerank(self, query, contents):
            # MiniLM strongly prefers fluent prose over the pipe-delimited table.
            return [7.0 if ' | ' not in c else 5.0 for c in contents]
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(rerank_module,'load',lambda:ProsePreferringModel())
    url='https://games.test/2026-medals'
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'2026 Winter Games medal table Borelia gold'})
    outline=inspected.json()['outline']
    assert outline[0]['kind']=='table'
    opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':outline[0]['slice_id']})
    assert opened.status_code==200 and 'Borelia | 2 | 2' in opened.json()['content']


def test_inspect_court_holding_beats_long_judge_list_and_commentary_header(monkeypatch):
    import rerank as rerank_module
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    judge_list=('Recused - Justice Alpha (Author) - Justice Beta. ' + 'Docket notes and appearances for counsel. ' * 45)
    holding=('Opinion of the Court. The court held that notice is required before revoking a ferry license under due process. ' * 6)
    html=f'<main><h1>Alpha v. Harbor State</h1><h2>Case Header</h2><p>{judge_list}</p><h2>Opinion</h2><p>{holding}</p></main>'
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    class JudgeHeaderModel:
        def rerank(self, query, contents):
            return [6.5 if 'Recused' in c else 5.5 for c in contents]
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(rerank_module,'load',lambda:JudgeHeaderModel())
    response=client.post('/inspect',json={'contract':'agent-search/1','url':'https://court.test/alpha','query':'Alpha v. Harbor State 412 U.S. 123 majority opinion due process'})
    outline=response.json()['outline']
    assert outline[0]['title'].startswith('Opinion')


def test_inspect_release_slice_handles_slash_dates_in_compact_json(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    early='{"releases":[' + ','.join(f'{{"title":"Announcing Cobalt 1.{i}.0","url":"2016/09/{10+i}/Cobalt-1.{i}.0/"}}' for i in range(1,16)) + ']}'
    latest='{"title":"Announcing Cobalt 2.5.0","url":"2025/02/20/Cobalt-2.5.0/"},{"title":"Announcing Cobalt 2.6.0","url":"2025/05/15/Cobalt-2.6.0/"}'
    text = early + '\n' + ('padding line ' * 160) + '\n' + latest
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':text,'content':text.encode(),'content_type':'text/plain','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    url='https://cobalt.test/releases.json'
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'newest Cobalt stable release as of April 1, 2025'})
    first=inspected.json()['outline'][0]
    opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':first['slice_id']})
    assert opened.status_code==200 and '2025/02/20/Cobalt-2.5.0/' in opened.json()['content']


def test_inspect_merges_short_neighbour_slice_and_opens_cold(monkeypatch):
    import rerank as rerank_module
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    filler=('Background history sentence about unrelated archive records. ' * 40)
    html=(f'<main><h1>Protocol Manual</h1>'
          f'<h2>Idempotent Rules</h2><p>A request method is idempotent if repeated calls share the same effect.</p>'
          f'<h3>Edge Exception</h3><p>Retry safety requires explicit client confirmation.</p>'
          f'<h2>Background</h2><p>{filler}</p>'
          f'<h2>Appendix</h2><p>{filler}</p></main>')
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    class NeutralModel:
        def rerank(self, query, contents): return [1.0] * len(contents)
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(rerank_module,'load',lambda:NeutralModel())
    url='https://merge.test/manual'
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'idempotent retry safety'})
    first=inspected.json()['outline'][0]
    assert '.m' in first['slice_id']
    assert first['tokens'] <= 520
    # Cold /open after clearing cache must reconstruct verbatim merged slice.
    server.cache.clear()
    opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':first['slice_id']})
    assert opened.status_code==200
    assert 'same effect' in opened.json()['content'] and 'explicit client confirmation' in opened.json()['content']


def test_small_table_trims_to_matching_rows_drops_intro_prose_and_handles_missing_row(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,'FIXTURE_MODE',False)
    html=(
        '<main><h1>2026 Regional Summary</h1>'
        '<p>This introductory paragraph describes the national total across all provinces in detail for context.</p>'
        '<table><caption>Regional Totals</caption>'
        '<thead><tr><th>Region</th><th>Count</th><th>Change</th></tr></thead><tbody>'
        '<tr><td>North</td><td>100</td><td>+5</td></tr>'
        '<tr><td>South</td><td>200</td><td>+8</td></tr>'
        '<tr><td>East</td><td>150</td><td>+3</td></tr>'
        '<tr><td>West</td><td>175</td><td>+6</td></tr>'
        '<tr><td>Central</td><td>120</td><td>+2</td></tr>'
        '<tr><td>Coast</td><td>190</td><td>+9</td></tr>'
        '</tbody></table></main>'
    )
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda q,items:items)
    url='https://small-table.test/summary'
    # Two named rows in a 6-row table (below the old 10-row limit) + prose dropped.
    inspected=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'Regional Summary North and Coast change'})
    tbl=next(s for s in inspected.json()['outline'] if s['kind']=='table')
    assert '.r' in tbl['slice_id']
    server.cache.clear()
    opened=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':tbl['slice_id']})
    assert opened.status_code==200
    body=opened.json()['content']
    assert 'Regional Totals' in body and 'Region | Count | Change' in body
    assert 'North | 100 | +5' in body and 'Coast | 190 | +9' in body
    assert 'South' not in body and 'East' not in body
    assert 'describes the national total' not in body
    # Missing row must keep the full table untouched (never guess a row).
    missed=client.post('/inspect',json={'contract':'agent-search/1','url':url,'query':'Regional Summary Atlantis change'})
    tbl_full=next(s for s in missed.json()['outline'] if s['kind']=='table')
    assert '.r' not in tbl_full['slice_id']
    opened_full=client.post('/open',json={'contract':'agent-search/1','url':url,'slice_id':tbl_full['slice_id']})
    assert opened_full.status_code==200 and 'North | 100 | +5' in opened_full.json()['content'] and 'Coast | 190 | +9' in opened_full.json()['content']
