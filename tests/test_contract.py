import os
os.environ["FIXTURE_MODE"]="1"
from fastapi.testclient import TestClient
import server
from server import app, FIXTURE_URL
from models import WARNING_CODES, ERROR_CODES
client=TestClient(app)
def test_official_code_sets_keep_blocked_as_error():
    assert 'blocked' in ERROR_CODES and 'blocked' not in WARNING_CODES
def payload(path, extra): return {"contract":"agent-search/1",**extra}
def test_open_without_inspect_and_ids_survive_cache_clear():
    body=payload("/open",{"url":FIXTURE_URL,"slice_id":server.fixture_page()["slice_id"]})
    first=client.post("/open",json=body); assert first.status_code==200
    server.cache.clear()
    second=client.post("/inspect",json=payload("/inspect",{"url":FIXTURE_URL,"query":"weekend"}))
    assert second.status_code==200 and second.json()["outline"][0]["slice_id"]==body["slice_id"]
def test_unknown_slice():
    r=client.post("/open",json=payload("/open",{"url":FIXTURE_URL,"slice_id":"missing"}))
    assert r.status_code==404 and r.json()=={"error":{"code":"not_found","message":"No such slice."}}
def test_contract_replies_under_limits():
    cases=[("/find",{"query":"Pine Harbor ferry weekend schedule","role":None,"freshness":None},65536),("/inspect",{"url":FIXTURE_URL,"query":"weekend"},65536),("/open",{"url":FIXTURE_URL,"slice_id":server.fixture_page()["slice_id"]},262144)]
    for path, data, limit in cases:
        response=client.post(path,json=payload(path,data)); assert response.status_code==200; assert len(response.content)<=limit

def test_find_drops_candidate_with_malformed_url(monkeypatch):
    server.cache.clear(); monkeypatch.setattr(server,"FIXTURE_MODE",False)
    async def fake_search(*args):
        return [
            {"url":"https://rfc-ed itor.org/rfc/9999","title":"Bad URL","snippet":"bad"},
            {"url":"https://example.org/good","title":"Good URL","snippet":"good source"},
        ]
    async def fake_fetch(url,account=None,client=None,timeout=15,parse_pdf=False):
        return {"status":200,"url":url,"text":"<p>good source evidence</p>","content":b"html","content_type":"text/html","warnings":[]}
    monkeypatch.setattr(server,"search",fake_search); monkeypatch.setattr(server,"fetch",fake_fetch)
    response=client.post('/find',json=payload('/find',{"query":"good source","role":None,"freshness":None}))
    assert response.status_code==200
    assert [item['url'] for item in response.json()['results']]==['https://example.org/good']
