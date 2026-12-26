import json

import replay


def test_find_requests_deduplicates_and_skips_benchmark_test_sites(tmp_path):
    log=tmp_path/'run.txt'
    entries=[
        {'path':'/find','request':{'query':'invented sample','role':'finance','account':{'password':'hidden'}}},
        {'path':'/find','request':{'query':'invented sample','role':'finance'}},
        {'path':'/find','request':{'query':'private sample','role':None,
                                    'source':{'search_url':'https://fixture-x.sites.hack.produck.dev/search'}}},
    ]
    log.write_text(' '.join('INFO:agent-search:'+json.dumps(item) for item in entries),encoding='utf-8')
    assert replay.find_requests(log)==[{'query':'invented sample','role':'finance'}]


def test_compare_replays_ignores_timing_and_marks_output_changes():
    before={'records':[{'query_id':'a','find':{'results':[{'url':'https://sample.test/a'}]},
                       'pages':[{'url':'https://sample.test/a','seconds':1,'slices':[{'title':'First','content':'old'}]}]}]}
    after={'records':[{'query_id':'a','find':{'results':[{'url':'https://sample.test/a'}]},
                      'pages':[{'url':'https://sample.test/a','seconds':4,'slices':[{'title':'First','content':'new'}]}]}]}
    result=replay.compare_replays(before,after)
    assert result['changed_count']==1 and result['changed_queries'][0]['query_id']=='a'


def test_summarize_reports_find_times_empty_results_and_open_404s():
    data={'records':[{'find':{'seconds':1.0,'results':[{}]},'pages':[{'slices':[{'open_status':404}]}]},
                     {'find':{'seconds':3.0,'results':[]},'pages':[]}]}
    assert replay.summarize(data)=={'find_calls':2,'find_max_seconds':3.0,'find_median_seconds':2.0,
                                    'empty_results':1,'open_404s':1}
