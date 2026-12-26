import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

import rank
import search
import server
from rerank import SerialReranker


def test_fragment_canonical_and_exact_text_dedup_preserves_different_values():
    assert search.clean_candidate_url('https://same.test/page#section') == 'https://same.test/page'
    first = {'url': 'https://same.test/a', 'canonical': 'https://same.test/canonical', 'text': 'Cash 10'}
    canonical_duplicate = {'url': 'https://same.test/canonical', 'canonical': None, 'text': 'Cash 11'}
    text_duplicate = {'url': 'https://else.test/copy', 'canonical': None, 'text': 'Cash 10'}
    distinct = {'url': 'https://same.test/b', 'canonical': None, 'text': 'Cash 12'}
    kept = server._dedupe_pages([first, canonical_duplicate, text_duplicate, distinct])
    assert [page['url'] for page in kept] == ['https://same.test/a', 'https://same.test/b']


def test_same_site_canonical_is_used_and_cross_site_canonical_is_ignored():
    html = '<link rel="canonical" href="/preferred#part"><p>body</p>'
    assert server._canonical_url(html, 'https://www.same.test/page') == 'https://www.same.test/preferred'
    assert server._canonical_url('<link rel="canonical" href="https://else.test/x">', 'https://same.test/page') is None


class FakeResponse:
    def __init__(self, body): self.body = body
    def raise_for_status(self): pass
    def json(self): return self.body


class FakeDiscoveryClient:
    def __init__(self, answer=''): self.answer = answer; self.wiki_queries = []; self.bodies = []
    async def post(self, url, json, timeout):
        self.bodies.append(json)
        return FakeResponse({'answer': self.answer if json.get('include_answer') else '',
                             'results': [{'url': 'https://ordinary.test/item', 'title': 'Ordinary', 'content': 'snippet'}]})
    async def get(self, url, params, timeout):
        query = params['srsearch']; self.wiki_queries.append(query)
        return FakeResponse({'query': {'search': [
            {'title': f'{query} Reference {i}', 'snippet': 'wiki'} for i in range(params['srlimit'])
        ]}})


def test_rfc_canonical_sources_are_first_and_ordered(monkeypatch):
    monkeypatch.setattr(search, '_get', lambda key: None)
    monkeypatch.setattr(search, '_put', lambda key, items: None)
    client = FakeDiscoveryClient()
    items = asyncio.run(search.search('RFC 24680 runtime requirements', client=client))
    assert [x['url'] for x in items[:2]] == [
        'https://www.rfc-editor.org/rfc/rfc24680.html',
        'https://datatracker.ietf.org/doc/html/rfc24680',
    ]


def test_citation_canonical_sources_are_first_and_ordered(monkeypatch):
    monkeypatch.setattr(search, '_get', lambda key: None)
    monkeypatch.setattr(search, '_put', lambda key, items: None)
    items = asyncio.run(search.search('Example v State 412 U.S. 123 majority opinion', client=FakeDiscoveryClient()))
    assert [x['url'] for x in items[:2]] == [
        'https://supreme.justia.com/cases/federal/us/412/123/',
        'https://www.law.cornell.edu/supremecourt/text/412/123',
    ]


def test_junk_wikipedia_pages_and_binary_files_are_dropped():
    bad = [
        'https://en.wikipedia.org/wiki/Talk:Example',
        'https://en.wikipedia.org/wiki/User:Example',
        'https://en.wikipedia.org/wiki/Example?action=history',
        'https://en.wikipedia.org/w/index.php?title=Example&action=raw',
        'https://en.wikipedia.org/w/index.php?title=Example&oldid=123',
        'https://files.test/report.xlsx',
    ]
    assert all(search.clean_candidate_url(url) is None for url in bad)


def test_fact_queries_add_top_three_wikipedia_search_results(monkeypatch):
    monkeypatch.setattr(search, '_get', lambda key: None)
    monkeypatch.setattr(search, '_put', lambda key, items: None)
    client = FakeDiscoveryClient()
    items = asyncio.run(search.search('Olympic medal table history', client=client))
    wiki = [item for item in items if 'wikipedia.org/wiki/' in item['url']]
    assert len(wiki) == 3
    assert client.wiki_queries == ['Olympic medal table history']


def test_indirect_query_uses_answer_only_for_top_two_name_discovery(monkeypatch):
    monkeypatch.setattr(search, '_get', lambda key: None)
    monkeypatch.setattr(search, '_put', lambda key, items: None)
    monkeypatch.setenv('TAVILY_API_KEY','invented-test-key')
    answer = 'The observatory was named for physicist Mira Sol and astronomer Niko Vale.'
    client = FakeDiscoveryClient(answer)
    items = asyncio.run(search.search('birth year of the physicist an observatory is named after', client=client))
    assert any(body.get('include_answer') is True for body in client.bodies)
    assert client.wiki_queries[-2:] == ['Mira Sol', 'Niko Vale']
    assert len([item for item in items if item['title'].startswith(('Mira Sol', 'Niko Vale'))]) == 2
    assert all(answer not in str(item) for item in items)


def test_vendor_domains_and_vendor_match_precede_blog_low_trust():
    assert 'aws.amazon.com' in search.plan('AWS Lambda runtime', None)[0][1]
    assert rank.domain_trust('https://blog.aws.amazon.com/lambda', 'AWS Lambda quotas') == 0.95
    expected = {
        'Google Cloud': 'cloud.google.com', 'Cloudflare': 'cloudflare.com', 'Azure': 'azure.microsoft.com',
        'Go': 'go.dev', 'Ruby': 'ruby-lang.org', 'SQLite': 'sqlite.org',
        'Django': 'djangoproject.com', 'PostgreSQL': 'postgresql.org',
    }
    for product, domain in expected.items():
        assert domain in search.plan(f'{product} runtime docs', None)[0][1]


def test_subject_and_english_language_change_page_order():
    pages = [
        {'url': 'https://agency.test/filing', 'title': 'Annual filing', 'text': 'FY2023 balance sheet assets', 'language': 'en'},
        {'url': 'https://starbucks.test/filing', 'title': 'Starbucks annual filing', 'text': 'Starbucks FY2023 balance sheet assets', 'language': 'en'},
    ]
    assert rank.rank_pages(pages, 'Starbucks FY2023 balance sheet assets')[0]['url'] == 'https://starbucks.test/filing'
    langs = [
        {'url': 'https://facts.test/a', 'title': 'Census totals', 'text': 'population census total 2024', 'language': 'fr'},
        {'url': 'https://facts.test/b', 'title': 'Census totals', 'text': 'population census total 2024', 'language': 'en'},
    ]
    assert rank.rank_pages(langs, 'What is the census population total for 2024')[0]['language'] == 'en'


def test_trust_weight_is_three_and_official_still_wins():
    pages = [
        {'url': 'https://example.net/a', 'title': 'Facts', 'text': 'facts details'},
        {'url': 'https://agency.gov/a', 'title': 'Facts', 'text': 'facts details'},
    ]
    ranked = rank.rank_pages(pages, 'facts')
    assert ranked[0]['url'].endswith('/a') and ranked[0]['trust'] == 0.95
    assert abs(ranked[0]['rank_score'] - ranked[1]['rank_score'] - 1.35) < 0.001


def test_find_reranks_title_and_best_slice_with_role_text(monkeypatch):
    monkeypatch.setattr(server, 'FIXTURE_MODE', False)
    async def fake_search(*args):
        return [
            {'url':'https://find-rank.test/a','title':'Alpha product','snippet':'alpha'},
            {'url':'https://find-rank.test/b','title':'Beta product','snippet':'beta'},
        ]
    async def fake_fetch(url,*args,**kwargs):
        name='Alpha' if url.endswith('/a') else 'Beta'
        text=f'<h2>{name} runtime limits</h2><p>{name} runtime quota evidence.</p>'
        return {'status':200,'url':url,'text':text,'content':text.encode(),'content_type':'text/html','warnings':[]}
    seen=[]
    def fake_rerank(query,items):
        seen.append((query,[item['content'] for item in items],[item['slice_id'] for item in items]))
        return list(reversed(items))
    monkeypatch.setattr(server,'search',fake_search)
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',fake_rerank)
    request=server.FindRequest(contract='agent-search/1',query='product limits',role='engineering',freshness=None)
    result=asyncio.run(server.find(request))
    assert seen and 'limits quotas memory runtime' in seen[0][0]
    assert any('Alpha runtime quota evidence.' in content for content in seen[0][1])
    assert result['results'][0].url == seen[0][2][-1]


def test_find_keeps_canonical_rfc_order_after_reranking(monkeypatch):
    monkeypatch.setattr(server, 'FIXTURE_MODE', False)
    urls = [
        {'url':'https://www.rfc-editor.org/rfc/rfc24680.html','title':'RFC 24680','canonical_priority':0},
        {'url':'https://datatracker.ietf.org/doc/html/rfc24680','title':'RFC 24680','canonical_priority':1},
        {'url':'https://other.test/rfc','title':'RFC commentary'},
    ]
    async def fake_search(*args): return urls
    async def fake_fetch(url,*args,**kwargs):
        text=f'<h2>RFC 24680</h2><p>RFC 24680 content from {url}</p>'
        return {'status':200,'url':url,'text':text,'content':text.encode(),'content_type':'text/html','warnings':[]}
    monkeypatch.setattr(server,'search',fake_search)
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',lambda query,items:list(reversed(items)))
    request=server.FindRequest(contract='agent-search/1',query='RFC 24680 semantics',role=None,freshness=None)
    result=asyncio.run(server.find(request))
    assert [item.url for item in result['results'][:2]] == [urls[0]['url'],urls[1]['url']]


def test_five_concurrent_inspects_finish_with_single_reranker_worker(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(server, 'FIXTURE_MODE', False)
    server.cache.clear()
    html='<main><h2>Alpha target</h2><p>'+('alpha target evidence. '*100)+'</p><h2>Beta other</h2><p>'+('beta other evidence. '*100)+'</p></main>'
    async def fake_fetch(url,*args,**kwargs):
        return {'status':200,'url':url,'text':html,'content':html.encode(),'content_type':'text/html','warnings':[]}
    def slow_rerank(query,items):
        time.sleep(.6)
        return list(reversed(items))
    monkeypatch.setattr(server,'fetch',fake_fetch)
    monkeypatch.setattr(server,'rerank_slices',slow_rerank)
    def inspect(_):
        with TestClient(server.app) as client:
            return client.post('/inspect',json={'contract':'agent-search/1','url':'https://parallel-inspect.test/page','query':'target'}).status_code
    start=time.monotonic()
    with ThreadPoolExecutor(max_workers=5) as executor:
        statuses=list(executor.map(inspect,range(5)))
    assert statuses==[200]*5
    assert time.monotonic()-start<5.5


def test_reranker_cache_is_scoped_by_url_and_query():
    queue = SerialReranker()
    calls = []
    def reverse(query, items): calls.append(query); return list(reversed(items))
    async def run():
        items = [{'slice_id': 'a'}, {'slice_id': 'b'}]
        first = await queue.order('https://one.test', 'topic role', items, reverse)
        cached = await queue.order('https://one.test', 'topic role', items, reverse)
        other_url = await queue.order('https://two.test', 'topic role', items, reverse)
        return first, cached, other_url
    first, cached, other_url = asyncio.run(run())
    assert [x['slice_id'] for x in first] == ['b', 'a']
    assert [x['slice_id'] for x in cached] == ['b', 'a']
    assert [x['slice_id'] for x in other_url] == ['b', 'a'] and len(calls) == 2
    queue.executor.shutdown(wait=True)


def test_timed_out_queued_reranker_work_is_cancelled():
    queue = SerialReranker()
    started = __import__('threading').Event()
    release = __import__('threading').Event()
    second_ran = []
    def blocker(query, items): started.set(); release.wait(.3); return items
    def queued(query, items): second_ran.append(True); return items
    async def run():
        first = asyncio.create_task(queue.order('https://one.test', 'first', [{'slice_id':'1'},{'slice_id':'2'}], blocker, .02))
        await asyncio.to_thread(started.wait, .2)
        await queue.order('https://two.test', 'second', [{'slice_id':'3'},{'slice_id':'4'}], queued, .02)
        await first
        release.set()
        await asyncio.sleep(.05)
    asyncio.run(run())
    assert second_ran == []
    queue.executor.shutdown(wait=True, cancel_futures=True)
