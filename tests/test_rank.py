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


def test_document_terms_are_downweighted_for_rfc_section_relevance():
    slices=[
        {'slice_id':'intro','kind':'section','title':'RFC 9110 HTTP Semantics','tokens':300,
         'content':'RFC 9110 HTTP Semantics\nThis document defines HTTP semantics and methods.'},
        {'slice_id':'idempotent','kind':'section','title':'Idempotent Methods','tokens':90,
         'content':'RFC 9110 HTTP Semantics > Idempotent Methods\nAn idempotent method has the same intended effect after repeated requests.'},
        {'slice_id':'status','kind':'section','title':'Status Codes','tokens':100,
         'content':'RFC 9110 HTTP Semantics > Status Codes\nStatus code details and response fields.'},
    ]
    ranked=rank_slices(slices,'RFC 9110 HTTP semantics idempotent methods',document_context='https://rfc.test/rfc9110 RFC 9110 HTTP Semantics')
    assert ranked[0]['slice_id']=='idempotent'


def test_document_terms_leave_inventories_table_above_auditor_report():
    slices=[
        {'slice_id':'auditor','kind':'section','title':'Independent Auditor Report','tokens':200,
         'content':'Acme Corporation Inc Form 10-K Annual Report FY2023 > Auditor opinion\nOpinion that the financial statements are presented fairly.'},
        {'slice_id':'balance','kind':'table','title':'Consolidated Balance Sheets','tokens':150,
         'content':'Acme Corporation Inc Form 10-K Annual Report FY2023 > Balance Sheets\nInventories | 142 | 138\nCash | 450 | 421'},
    ]
    ranked=rank_slices(slices,'Acme Corporation Form 10-K annual report FY2023 inventories',
                       document_context='https://sec.test/acme 10-K Acme Corporation Inc Annual Report FY2023')
    assert ranked[0]['slice_id']=='balance'


def test_country_row_chunk_wins_medal_table_query():
    slices=[
        {'slice_id':'japan','kind':'table','title':'Medal table rows Japan through Korea','tokens':120,
         'content':'2000 Sydney Summer Olympics > Medal table\nCountry | Gold | Total\nJapan | 5 | 18\nKorea | 8 | 28'},
        {'slice_id':'australia','kind':'table','title':'Medal table rows Australia through Italy','tokens':120,
         'content':'2000 Sydney Summer Olympics > Medal table\nCountry | Gold | Total\nAustralia | 58 | 132\nItaly | 13 | 34'},
    ]
    ranked=rank_slices(slices,'Japan Olympic medal table',document_context='https://wiki.test/Japan 2000 Sydney Summer Olympics Medal Table')
    assert ranked[0]['slice_id']=='japan'


def test_repeated_page_header_slices_are_always_below_content():
    header='RFC 9110 | HTTP Semantics | June 2022'
    slices=[{'slice_id':'header','kind':'section','title':header,'tokens':12,'content':header}]
    slices += [{'slice_id':str(i),'kind':'section','title':f'Section {i}', 'tokens':100,
                'content':header+'\n'+f'Specific content about method {i} and details.'} for i in range(7)]
    ranked=rank_slices(slices,'RFC 9110 HTTP Semantics method details',document_context=header)
    assert ranked.index(slices[0]) >= 5


def test_reranker_query_drops_document_terms_but_falls_back_when_under_two_remain():
    from rank import slice_query
    assert slice_query('RFC 9110 HTTP semantics idempotent methods', 'https://rfc.test/rfc9110 RFC 9110 HTTP Semantics') == 'idempotent method'
    full='RFC 9110 idempotent'
    assert slice_query(full, 'https://rfc.test/rfc9110 RFC 9110') == full



def test_release_history_with_many_dates_beats_one_release_page():
    pages = [
        {'url':'https://project.test/releases/2025-04','title':'Project 4.8 Release','text':'Released 2025-04-10 with new features.'},
        {'url':'https://project.test/release-history','title':'Release history','text':'Chronology of releases: 2022-01-01, 2023-03-02, 2024-06-10, 2025-04-10. Release history.'},
    ]
    assert rank_pages(pages, 'newest release in the series as of 2025')[0]['title'] == 'Release history'


def test_first_hand_measured_evidence_beats_expert_listicle():
    pages = [
        {'url':'https://reviews.test/best','title':'Best tools: top 10 compared by experts','text':'Experts compare the best tools.'},
        {'url':'https://lab.test/results','title':'Benchmark results','text':'We tested the runtime. I ran three trials. Median duration was 42 milliseconds.',
         'slices':[{'kind':'table','title':'Results','content':'Test | Duration\nA | 42 ms','tokens':10}]},
    ]
    assert rank_pages(pages, 'real test benchmark measured runtime')[0]['url'].endswith('/results')


def test_court_case_title_with_both_parties_beats_citation_only():
    pages = [
        {'url':'https://law.test/citing','title':'Northwind v. Harbor cited in Acme v. United States','text':'Cites Acme v. United States.'},
        {'url':'https://courtlistener.com/opinion','title':'Acme v. United States','text':'Opinion for Acme v. United States.'},
    ]
    assert rank_pages(pages, 'Acme v. United States 555 U.S. 123')[0]['url'].endswith('/opinion')


def test_financial_filing_with_requested_row_beats_separate_cover_filing():
    pages = [
        {'url':'https://issuer.test/filing-cover','title':'Acme FY2025 Form 10-K','text':'Annual filing and auditor opinion.'},
        {'url':'https://issuer.test/exhibit-13','title':'Acme FY2025 Exhibit 13 financial statements','slices':[
            {'kind':'table','title':'Consolidated Balance Sheets','content':'Inventories | 44 | 40\nCash | 81 | 75','tokens':12}], 'text':'Inventories 44 40'},
    ]
    assert rank_pages(pages, 'Acme FY2025 form 10-K balance sheet inventories')[0]['url'].endswith('/exhibit-13')


def test_exact_product_role_page_beats_vendor_announcement_and_other_product():
    pages = [
        {'url':'https://vendor.test/blog/launch','title':'Widget launch announcement','text':'Widget runtime quotas and pricing.'},
        {'url':'https://vendor.test/docs/gadget/quotas','title':'Gadget quota documentation','text':'Gadget runtime quotas.'},
        {'url':'https://vendor.test/docs/widget/quotas','title':'Widget quota documentation','text':'Widget runtime quota limits.'},
    ]
    assert rank_pages(pages, 'Widget runtime quotas', 'engineering limits quotas runtime')[0]['url'].endswith('/widget/quotas')


def test_second_hop_candidate_is_checked_against_birthplace_clue():
    pages = [
        {'url':'https://en.wikipedia.org/wiki/Designer_A','title':'Designer A','second_hop_name':'Designer A','text':'Architect and designer, born in Sweden.'},
        {'url':'https://en.wikipedia.org/wiki/Designer_B','title':'Designer B','second_hop_name':'Designer B','text':'Architect and designer, born in Denmark.'},
    ]
    assert rank_pages(pages, 'birth year of the architect born in Denmark', 'architect')[0]['title'] == 'Designer B'
