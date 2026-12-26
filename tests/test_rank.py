from rank import rank_pages, rank_slices

def test_role_changes_order_using_fetched_body():
    pages=[{'url':'https://agency.gov/a','text':'astronomy observatory launch telescope'}, {'url':'https://shop.example/b','text':'ferry schedule runtime weekend departures'}]
    assert rank_pages(pages,'launch',None)[0]['url'].endswith('/a')
    assert rank_pages(pages,'launch','ferry schedule runtime')[0]['url'].endswith('/b')

def test_official_primary_source_bonus():
    pages=[{'url':'https://blog.example/x','text':'same evidence 2024'}, {'url':'https://agency.gov/y','text':'same evidence 2024'}]
    assert rank_pages(pages,'same evidence')[0]['url'].endswith('/y')

def test_exact_period_beats_other_year():
    pages=[{'url':'https://x.test/2022','title':'Old 2022','text':'annual statement'}, {'url':'https://x.test/2023','title':'Annual 2023','text':'annual statement'}]
    assert rank_pages(pages,'annual 2023')[0]['url'].endswith('/2023')

def test_official_trust_beats_blog_with_similar_text():
    pages=[{'url':'https://blog.example/story','title':'Topic','text':'topic evidence details'}, {'url':'https://agency.gov/topic','title':'Topic','text':'topic evidence details'}]
    ranked=rank_pages(pages,'topic')
    assert ranked[0]['url'].endswith('/topic') and ranked[0]['trust']>=.9
    assert ranked[1]['trust']==.3

def test_encyclopedia_and_unknown_trust():
    pages=[{'url':'https://unknown.example/a','text':'same'}, {'url':'https://wikipedia.org/a','text':'same'}]
    ranked=rank_pages(pages,'same')
    assert ranked[0]['trust']>=.8 and ranked[1]['trust']==.5

def test_relevance_coverage_beats_short_table_tail():
    pages=[{'url':'https://x.test/tail','slices':[{'title':'Balance sheet','content':'Inventories and other assets','kind':'table','tokens':300}]},
           {'url':'https://x.test/short','slices':[{'title':'Balance sheet','content':'Inventories','kind':'table','tokens':76}]}]
    assert rank_pages(pages,'balance sheet inventories assets')[0]['url'].endswith('/tail')

def test_vendor_role_topic_beats_lower_trust_blog():
    pages=[{'url':'https://blog.example/pricing','title':'Pricing','slices':[{'title':'Pricing','content':'Product pricing and billing plans','kind':'section','tokens':30}]},
           {'url':'https://product.example/pricing','title':'Pricing','slices':[{'title':'Pricing','content':'Product pricing and billing plans','kind':'section','tokens':30}]}]
    ranked=rank_pages(pages,'product pricing','pricing billing')
    assert ranked[0]['url'].endswith('/pricing') and ranked[0]['trust']>=.9

def test_role_topic_cannot_put_lower_trust_page_above_official():
    pages=[{'url':'https://blog.example/pricing','title':'Product pricing','slices':[{'title':'Pricing billing','content':'product pricing billing costs','kind':'section','tokens':40}]},
           {'url':'https://product.example/pricing','title':'Product pricing','slices':[{'title':'Pricing billing','content':'product pricing billing costs','kind':'section','tokens':40}]}]
    assert rank_pages(pages,'product pricing','pricing billing')[0]['url'].startswith('https://product.example')

def test_slice_relevance_rewards_distinct_terms_and_penalizes_short_tail():
    from rank import rank_slices
    slices=[{'title':'Balance sheet','content':'Inventories assets liabilities','kind':'table','tokens':210},
            {'title':'Balance sheet','content':'Inventories','kind':'table','tokens':76}]
    assert rank_slices(slices,'balance sheet inventories assets')[0] is slices[0]

def test_as_of_date_prefers_recent_past_and_boilerplate_goes_last():
    slices=[{'title':'References','content':'Reference 2025-05-30','kind':'section','tokens':20},
            {'title':'Facts','content':'Status recorded 2025-02-01','kind':'section','tokens':30},
            {'title':'Explore prizes and laureates','content':'Status recorded 2025-01-30','kind':'section','tokens':30}]
    ranked=rank_slices(slices,'status as of June 1, 2025')
    assert ranked[0]['title']=='Facts'
    assert all(item['title'] in {'References','Explore prizes and laureates'} for item in ranked[1:])

def test_table_chunks_merge_small_tail():
    from slice import parse_page
    rows=''.join(f'<tr><td>Account {i}</td><td>{"x"*80}</td></tr>' for i in range(90))
    page=parse_page('<table><tr><th>Name</th><th>Value</th></tr>'+rows+'</table>')
    tables=[s for s in page['slices'] if s['kind']=='table']
    assert len(tables)>1 and all(len(s['content'])<=3600 for s in tables)
    assert len(tables)==1 or len(tables[-1]['content'])>=600

