from fastapi.testclient import TestClient
import os
os.environ["FIXTURE_MODE"] = "1"
from server import app, FIXTURE_URL, SLICE_ID
client = TestClient(app)
def test_contract_round_trip():
    found = client.post("/find", json={"contract":"agent-search/1", "query":"Pine Harbor ferry weekend schedule", "role":None, "freshness":None})
    assert found.status_code == 200 and found.json()["results"][0]["url"] == FIXTURE_URL
    inspected = client.post("/inspect", json={"contract":"agent-search/1", "url":FIXTURE_URL, "query":"weekend schedule"})
    assert inspected.status_code == 200 and inspected.json()["outline"][0]["slice_id"] == SLICE_ID
    opened = client.post("/open", json={"contract":"agent-search/1", "url":FIXTURE_URL, "slice_id":SLICE_ID})
    assert opened.status_code == 200 and "Saturday and Sunday" in opened.json()["content"]
def test_open_unknown_is_404():
    r=client.post("/open", json={"contract":"agent-search/1", "url":FIXTURE_URL, "slice_id":"missing"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
