from rank import rank_pages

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
