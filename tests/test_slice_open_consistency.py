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


def test_markdown_docket_headers_and_boilerplate_sections_rank_last():
    from rank import is_caption_or_header, is_low_value_slice, rank_slices
    inline_docket = {
        'slice_id': '1-a', 'kind': 'section', 'title': 'North v. South, 500 U.S. 10 (1990)',
        'tokens': 120,
        'content': 'North v. South, 500 U.S. 10 (1990)\n**Argued:**December 9, 1989 **Reargued:**December 7, 1990 **Decided:**June 1, 1991',
    }
    multiline_docket = {
        'slice_id': '2-b', 'kind': 'section', 'title': 'U.S. Supreme Court',
        'tokens': 100,
        'content': '**North v. South**\n**No. 155**\n**Argued January 15, 1990**\n**Decided March 18, 1990**',
    }
    bibtex = {
        'slice_id': '3-c', 'kind': 'section', 'title': 'Export citation',
        'tokens': 80,
        'content': 'Paper Title > Export citation\n%0 Conference Proceedings\n%T Sample Paper',
    }
    whats_next = {
        'slice_id': '4-d', 'kind': 'section', 'title': "Security guide > What's next",
        'tokens': 80,
        'content': "Security guide > What's next\n- See the networking guide.\n- See IAM controls.",
    }
    related = {
        'slice_id': '5-e', 'kind': 'section', 'title': 'Related content:',
        'tokens': 60,
        'content': 'Related content:\nAnother article from the archive.',
    }
    nav_menu = {
        'slice_id': '6-f', 'kind': 'section', 'title': 'Facts',
        'tokens': 40,
        'content': 'Facts\nNavigate to: Summary-- Facts-- Lecture-- Biographical-- Photo gallery--',
    }
    opinion = {
        'slice_id': '7-g', 'kind': 'section', 'title': 'Opinion',
        'tokens': 220,
        'content': 'We hold that equal access applies to every public facility under the Fourteenth Amendment.',
    }
    assert is_caption_or_header(inline_docket)
    assert is_caption_or_header(multiline_docket)
    assert is_low_value_slice(bibtex)
    assert is_low_value_slice(whats_next)
    assert is_low_value_slice(related)
    assert is_low_value_slice(nav_menu)
    ordered = rank_slices(
        [inline_docket, multiline_docket, bibtex, whats_next, related, nav_menu, opinion],
        'North v. South 500 U.S. 10 majority opinion equal access',
    )
    assert ordered[0]['slice_id'] == '7-g'


def test_project_table_excludes_context_and_as_of_and_prefers_primary_column():
    from slice import project_table_slice, split_table_content
    medal_table = {
        'slice_id': '1-m', 'kind': 'table', 'title': '1999 Regional Games medal table', 'tokens': 200,
        'content': (
            '1999 Regional Games medal table\n'
            'Rank | Country | Gold | Silver | Bronze | Total\n'
            '1 | Northland | 10 | 5 | 4 | 19\n'
            '2 | Valoria | 8 | 5 | 16 | 29\n'
            '3 | Solaria | 6 | 4 | 2 | 12\n'
            '4 | Independent Regional Entry | 0 | 1 | 2 | 3'
        ),
    }
    projected = project_table_slice(
        medal_table,
        '1999 Regional Games overall medal table Valoria bronze medals country row',
        document_context='https://example.org/1999_Regional_Games_medal_table 1999 Regional Games medal table',
    )
    assert 'Valoria | 8 | 5 | 16 | 29' in projected['content']
    assert 'Independent Regional Entry' not in projected['content']

    types_table = {
        'slice_id': '2-t', 'kind': 'table', 'title': 'Numeric Types', 'tokens': 220,
        'content': (
            'Table 2.1. Numeric Types\n'
            'Name | Storage Size | Description | Range\n'
            'tiny | 2 bytes | small integer | -32768 to +32767\n'
            'whole | 4 bytes | standard integer | -2147483648 to +2147483647\n'
            'exactdec | variable | user-specified precision | up to 100 digits\n'
            'float32 | 4 bytes | variable precision | 6 digits\n'
            'float64 | 8 bytes | variable precision | 15 digits'
        ),
    }
    _, header, data_rows = split_table_content(types_table['content'])
    assert header == ['Name | Storage Size | Description | Range']
    assert data_rows[0].startswith('tiny | ')
    projected_types = project_table_slice(
        types_table,
        'WidgetDB 9 numeric types table storage size range float32 float64 precision',
        document_context='https://widgetdb.org/docs/9/numeric.html Numeric Types',
    )
    assert 'float32 | 4 bytes' in projected_types['content']
    assert 'float64 | 8 bytes' in projected_types['content']
    assert 'exactdec | variable' not in projected_types['content']

    unsupported = {
        'slice_id': '3-u', 'kind': 'table', 'title': 'Unsupported previous releases', 'tokens': 160,
        'content': (
            'Unsupported previous releases\n'
            'Series | Latest | End of support\n'
            '4.1 | 4.1.9 | December 3, 2025\n'
            '4.0 | 4.0.8 | April 2, 2025\n'
            '3.9 | 3.9.7 | January 1, 2024\n'
            '3.8 | 3.8.6 | October 1, 2023'
        ),
    }
    untouched = project_table_slice(
        unsupported,
        'Widget latest LTS series as of December 31, 2025 official release notes',
        document_context='https://widget.org/download How to get Widget',
    )
    assert untouched['slice_id'] == '3-u'


def test_rank_slices_prefers_primary_tables_and_supported_versions():
    from rank import rank_slices
    delta_table = {
        'slice_id': '1-d', 'kind': 'table', 'title': 'List of official changes by country', 'tokens': 80,
        'content': 'Changes in medal standings\nNOC | Gold | Silver | Bronze | Net change\nJapan | +1 | −1 | 0 | 0\nSpain | 0 | 0 | +1 | +1',
    }
    main_table = {
        'slice_id': '2-m', 'kind': 'table', 'title': '2004 Summer Games medal table', 'tokens': 120,
        'content': '2004 Summer Games medal table\nRank | NOC | Gold | Silver | Bronze | Total\n5 | Japan | 16 | 9 | 12 | 37\n20 | Spain | 3 | 11 | 6 | 20',
    }
    assert rank_slices([delta_table, main_table], '2004 Summer Games overall medal table Japan Spain silver bronze')[0]['slice_id'] == '2-m'

    deriv_table = {
        'slice_id': '3-f', 'kind': 'table', 'title': 'Fair Value of Derivative Instruments in the Consolidated Balance Sheets', 'tokens': 140,
        'content': 'Fair Value of Derivative Instruments in the Consolidated Balance Sheets\nItem | 2022 | 2021\nHedging assets | 10 | 12\nTotal assets | 10 | 12',
    }
    balance_sheet = {
        'slice_id': '4-b', 'kind': 'table', 'title': 'Consolidated Balance Sheets', 'tokens': 140,
        'content': 'Consolidated Balance Sheets\nItem | 2022 | 2021\nTotal current assets | 500 | 450\nTotal assets | 1000 | 900',
    }
    assert rank_slices([deriv_table, balance_sheet], 'Acme 2022 10-K Consolidated Balance Sheets total current assets')[0]['slice_id'] == '4-b'

    unsupported = {
        'slice_id': '5-u', 'kind': 'table', 'title': 'Unsupported previous releases', 'tokens': 120,
        'content': 'Unsupported previous releases\nSeries | Latest | End\n4.1 | 4.1.9 | December 3, 2025\n4.0 | 4.0.8 | April 2, 2025',
    }
    supported = {
        'slice_id': '6-s', 'kind': 'table', 'title': 'Supported Versions', 'tokens': 100,
        'content': 'Supported Versions\nSeries | Latest | End\n5.2 LTS | 5.2.9 | April 2028\n4.2 LTS | 4.2.27 | April 2026',
    }
    assert rank_slices([unsupported, supported], 'Widget previous to latest LTS series as of December 31, 2025')[0]['slice_id'] == '6-s'


def test_deprecation_query_keeps_table_and_goodwill_subtable_demoted():
    from rank import rank_slices
    dep_table = {
        'slice_id': '1-d', 'kind': 'table', 'title': 'Table 1: Proposed modules deprecations', 'tokens': 90,
        'content': 'PEP 999 > Deprecated modules\nModule | Deprecated in | Removed in\nmod_a | 3.11 | 3.13\nmod_b | 3.11 | 3.13',
    }
    header = {
        'slice_id': '2-h', 'kind': 'section', 'title': 'PEP 999', 'tokens': 160,
        'content': 'PEP 999 Author: Jane Doe Discussions-To: forum',
    }
    assert rank_slices([header, dep_table], 'accepted Python standard library deprecation table mod_a mod_b')[0]['slice_id'] == '1-d'

    gw = {
        'slice_id': '3-g', 'kind': 'table', 'title': 'Goodwill and Acquired Intangible Assets', 'tokens': 160,
        'content': 'Goodwill and Acquired Intangible Assets\nItem | 2023 | 2022\nBalance | 100 | 90',
    }
    bs = {
        'slice_id': '4-b', 'kind': 'table', 'title': 'Consolidated Balance Sheets', 'tokens': 200,
        'content': 'Consolidated Balance Sheets\nItem | 2023 | 2022\nTotal assets | 500 | 450',
    }
    assert rank_slices([gw, bs], 'Acme FY2023 Form 10-K Consolidated Balance Sheets total assets')[0]['slice_id'] == '4-b'
    # When query explicitly asks for goodwill, do not penalize goodwill sub-table.
    assert rank_slices([bs, gw], 'Acme FY2023 annual report goodwill intangible assets')[0]['slice_id'] == '3-g'


def test_merge_neighbor_slice_joins_top_companion_when_non_adjacent():
    from slice import merge_neighbor_slice
    s1 = {'slice_id': '1-a', 'kind': 'section', 'title': 'Benchmark', 'tokens': 60, 'content': 'Benchmark\n19 October 2026 One 2-core server, 10,000 jobs.'}
    s2 = {'slice_id': '2-b', 'kind': 'section', 'title': 'Benchmark', 'tokens': 120, 'content': 'Benchmark\nMiddle setup details and script references.'}
    s3 = {'slice_id': '3-c', 'kind': 'section', 'title': 'Benchmark', 'tokens': 70, 'content': 'Benchmark\nAlpha used 75 MB and Beta used 510 MB.'}
    s4 = {'slice_id': '4-d', 'kind': 'section', 'title': 'Benchmark', 'tokens': 90, 'content': 'Benchmark\nClosing notes and appendix links.'}
    merged = merge_neighbor_slice(s3, [s1, s2, s3, s4], next_slice=s1)
    assert merged['slice_id'] == '1-a.m3-c'
    assert '19 October 2026' in merged['content'] and '75 MB' in merged['content']


def test_inspect_trims_outline_when_top_slice_is_projected_table(monkeypatch):
    from fastapi.testclient import TestClient
    import server
    server.cache.clear()
    monkeypatch.setattr(server, 'FIXTURE_MODE', False)
    rows = ''.join(f'<tr><td>{i}</td><td>Land{i}</td><td>{i}</td><td>{i+1}</td><td>{i+2}</td></tr>' for i in range(1, 10))
    extra = ''.join(f'<h2>Background {i}</h2><p>'+('General history text. '*40)+'</p>' for i in range(8))
    html = f'<main><h1>2002 Regional Games medal table</h1><table><tr><th>Rank</th><th>Country</th><th>Gold</th><th>Silver</th><th>Bronze</th></tr>{rows}</table>{extra}</main>'
    async def fake_fetch(url, *args, **kwargs):
        return {'status': 200, 'url': url, 'text': html, 'content': html.encode(), 'content_type': 'text/html', 'warnings': []}
    monkeypatch.setattr(server, 'fetch', fake_fetch)
    monkeypatch.setattr(server, 'rerank_slices', lambda q, items: items)
    with TestClient(server.app) as client:
        res = client.post('/inspect', json={'contract': 'agent-search/1', 'url': 'https://example.org/2002_Regional_Games_medal_table', 'query': '2002 Regional Games medal table Land4 bronze'})
    assert res.status_code == 200
    outline = res.json()['outline']
    assert len(outline) == 1
    assert '.r' in outline[0]['slice_id']
    assert all(len(item['title']) <= 72 for item in outline)


def test_merge_includes_between_table_and_cold_open_works(monkeypatch):
    from slice import merge_neighbor_slice, parse_merged_slice_id, materialize_merged_slice
    s1 = {'slice_id': '1-a', 'kind': 'section', 'title': 'Queue Test', 'tokens': 55, 'content': 'Queue Test\n19 October 2026 One server, 10,000 jobs.'}
    s2 = {'slice_id': '2-b', 'kind': 'table', 'title': 'Queue Test · Millrace–Oxbow', 'tokens': 85, 'content': 'Queue Test\nQueue | Lost | Memory\nMillrace | 2 | 105 MB\nOxbow | 0 | 530 MB'}
    s3 = {'slice_id': '3-c', 'kind': 'section', 'title': 'Queue Test', 'tokens': 65, 'content': 'Queue Test\nMillrace used 105 MB. I would pick Millrace.'}
    s4 = {'slice_id': '4-d', 'kind': 'section', 'title': 'Related', 'tokens': 15, 'content': 'Related\n- Raw CSV'}
    merged = merge_neighbor_slice(s3, [s1, s2, s3, s4], next_slice=s1)
    assert merged['slice_id'] == '1-a.m2-b.m3-c'
    assert '19 October 2026' in merged['content'] and 'Oxbow | 0 | 530 MB' in merged['content'] and 'I would pick Millrace' in merged['content']
    ids = parse_merged_slice_id(merged['slice_id'])
    assert ids == ('1-a', '2-b', '3-c')
    assert materialize_merged_slice(s1, s2, s3)['slice_id'] == merged['slice_id']


def test_footer_navigate_and_medal_infobox_demoted_behind_real_content():
    from rank import rank_slices
    sla = {'slice_id': '1-sla', 'kind': 'section', 'title': 'Pricing > Additional resources > SLA', 'tokens': 90, 'content': 'Pricing > Additional resources > SLA\nReview the SLA for pricing.'}
    pricing = {'slice_id': '2-p', 'kind': 'table', 'title': 'Pricing > Consumption billing', 'tokens': 90, 'content': 'Pricing > Consumption billing\nItem | Cost\nMonthly executions | $0.20'}
    assert rank_slices([sla, pricing], 'Widget pricing billing cost finance')[0]['slice_id'] == '2-p'

    nav = {'slice_id': '3-n', 'kind': 'section', 'title': 'Facts', 'tokens': 200, 'content': 'Facts\nNavigate to: Summary-- Facts-- Lecture-- Bio-- Photo--'}
    bio = {'slice_id': '4-b', 'kind': 'section', 'title': 'Life', 'tokens': 200, 'content': 'Life\nBorn on June 19, 1906 in Sample City.'}
    assert rank_slices([nav, bio], 'scientist birth date biography')[0]['slice_id'] == '4-b'

    infobox = {'slice_id': '5-i', 'kind': 'table', 'title': '2008 Summer Games medal table · Most gold medals–Medalling NOCs', 'tokens': 95, 'content': '2008 Summer Games medal table\nMost gold medals | Country\n8 | Northland'}
    medals = {'slice_id': '6-m', 'kind': 'table', 'title': '2008 Summer Games medal table · 1–Totals', 'tokens': 150, 'content': '2008 Summer Games medal table\nRank | NOC | Gold | Silver | Bronze | Total\n5 | Valoria | 16 | 10 | 15 | 41'}
    assert rank_slices([infobox, medals], '2008 Summer Games medal table Valoria')[0]['slice_id'] == '6-m'


def test_attribute_aware_slices_operative_holding_and_txt_field_header(monkeypatch):
    from rank import rank_slices

    # Birth year + encyclopedia lead boost beats non-dated narrative later in article.
    wiki_late = {
        'slice_id': '12-a', 'kind': 'section', 'title': 'Legacy', 'tokens': 140,
        'content': 'Legacy\nLater institutions adopted her naming conventions and preserved her correspondence.',
    }
    wiki_lead = {
        'slice_id': '1-b', 'kind': 'section', 'title': 'Lead', 'tokens': 140,
        'content': 'Ada Sample (1880-1950) was a pioneering physicist born in Northport.',
    }
    assert rank_slices(
        [wiki_late, wiki_lead],
        'birth year of physicist Ada Sample',
        document_context='https://en.wikipedia.org/wiki/Ada_Sample',
    )[0]['slice_id'] == '1-b'

    # Event year prefers slice stating the opening/launch year.
    event_bg = {
        'slice_id': '2-a', 'kind': 'section', 'title': 'Design', 'tokens': 120,
        'content': 'Design\nThe observatory used mirror glass fabricated across three workshops.',
    }
    event_yr = {
        'slice_id': '5-b', 'kind': 'section', 'title': 'Mission', 'tokens': 120,
        'content': 'Mission\nThe observatory was launched in 2003 from Cape Sample.',
    }
    assert rank_slices(
        [event_bg, event_yr],
        'launch year of the Sample observatory',
        document_context='https://en.wikipedia.org/wiki/Sample_Observatory',
    )[0]['slice_id'] == '5-b'

    # Namesake prefers slice explaining what the entity is named after.
    name_bg = {
        'slice_id': '2-c', 'kind': 'section', 'title': 'Geography', 'tokens': 120,
        'content': 'Geography\nThe river flows west through narrow valleys toward the coast.',
    }
    name_hit = {
        'slice_id': '4-d', 'kind': 'section', 'title': 'Name', 'tokens': 120,
        'content': 'Name\nThe river was named after explorer Simon Sample.',
    }
    assert rank_slices(
        [name_bg, name_hit],
        'namesake of the Sample River',
        document_context='https://en.wikipedia.org/wiki/Sample_River',
    )[0]['slice_id'] == '4-d'

    # Operative Supreme Court holding beats background paragraph citing multiple prior cases.
    prior_cases = {
        'slice_id': '1-p', 'kind': 'section', 'title': 'Opinion', 'tokens': 160,
        'content': 'Opinion\nIn earlier disputes we examined 310 U.S. 12 and 322 U.S. 45 regarding harbor fees.',
    }
    holding = {
        'slice_id': '4-h', 'kind': 'section', 'title': 'Opinion', 'tokens': 160,
        'content': 'Opinion\nWe hold that mandatory notice is essential to a fair trial and the judgment is reversed.',
    }
    assert rank_slices(
        [prior_cases, holding],
        'Alpha v. Harbor State 412 U.S. 123 holding',
    )[0]['slice_id'] == '4-h'

    # Plain-text registry file prepends missing camel/mixed-case field header verbatim in /inspect & /open.
    server.cache.clear()
    monkeypatch.setattr(server, 'FIXTURE_MODE', False)
    txt = (
        'Sample Registry\n'
        'Name | CodeNum | Source\n'
        + '\n'.join(f'entry-{i} | {100 + i} | RFC 1000' for i in range(1, 200))
        + '\nTargetCodeBE | 1013 | RFC 9999\nTargetCodeLE | 1014 | RFC 9999\n'
    )
    async def fake_fetch(url, *args, **kwargs):
        return {'status': 200, 'url': url, 'text': txt, 'content': txt.encode(), 'content_type': 'text/plain', 'warnings': []}
    monkeypatch.setattr(server, 'fetch', fake_fetch)
    monkeypatch.setattr(server, 'rerank_slices', lambda q, items: items)
    url = 'https://registry.test/codes.txt'
    with TestClient(server.app) as c:
        insp = c.post('/inspect', json={'contract': 'agent-search/1', 'url': url, 'query': 'registry TargetCodeBE TargetCodeLE CodeNum'})
        assert insp.status_code == 200
        first = insp.json()['outline'][0]
        opened = c.post('/open', json={'contract': 'agent-search/1', 'url': url, 'slice_id': first['slice_id']})
    assert opened.status_code == 200
    body = opened.json()['content']
    assert 'Name | CodeNum | Source' in body and 'TargetCodeBE | 1013' in body


def test_court_holding_respects_specific_claim_coverage_and_nav_arrows_demoted():
    from rank import rank_slices

    # Specific claim paragraph must beat generic "we hold" summary when query asks for specific terms.
    generic_hold = {
        'slice_id': '48-g', 'kind': 'section', 'title': 'Opinion', 'tokens': 200,
        'content': 'To summarize, we hold that procedural safeguards must apply during questioning in custody.',
    }
    specific_claim = {
        'slice_id': '37-s', 'kind': 'section', 'title': 'Opinion', 'tokens': 200,
        'content': 'The warning of the right to remain silent must be accompanied by the explanation that anything said can be used in court.',
    }
    assert rank_slices(
        [generic_hold, specific_claim],
        'Sample v. State 300 U.S. 10 majority opinion warning of right to remain silent explanation of use in court',
    )[0]['slice_id'] == '37-s'

    # Prev/next navigation box with ← ... → arrows must lose to article lead prose.
    nav_box = {
        'slice_id': '4-n', 'kind': 'section', 'title': 'Sample Observatory', 'tokens': 180,
        'content': 'Sample Observatory mission logo\n← Earlier Telescope Later Telescope →\nSeries index',
    }
    lead = {
        'slice_id': '5-l', 'kind': 'section', 'title': 'Sample Observatory', 'tokens': 180,
        'content': 'Sample Observatory is a space telescope named after astrophysicist Ada Sample.',
    }
    assert rank_slices(
        [nav_box, lead],
        'Sample Observatory namesake origin of name',
        document_context='https://en.wikipedia.org/wiki/Sample_Observatory',
    )[0]['slice_id'] == '5-l'
