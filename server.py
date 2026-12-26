import hashlib, json, logging, os, sys, time
from threading import RLock
from typing import Any
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from models import CONTRACT, FindReply, FindRequest, InspectReply, InspectRequest, OpenReply, OpenRequest, Result, SliceOutline
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent-search")
FIXTURE_URL = "https://pine-harbor.example/ferry"
FIXTURE_TEXT = "Pine Harbor Ferry Schedule\nWeekend departures\nSaturday and Sunday: 09:00 and 14:00."
TTL_SECONDS = 300
class TTLCache:
    def __init__(self): self._data = {}; self._lock = RLock()
    def get(self, url: str, account: Any):
        key = (url, json.dumps(account, sort_keys=True, separators=(",", ":")))
        with self._lock:
            item = self._data.get(key)
            if item is None: return None
            expires, value = item
            if expires <= time.monotonic(): self._data.pop(key, None); return None
            return value
    def set(self, url: str, account: Any, value: Any):
        key = (url, json.dumps(account, sort_keys=True, separators=(",", ":")))
        with self._lock: self._data[key] = (time.monotonic()+TTL_SECONDS, value)
    def clear(self):
        with self._lock: self._data.clear()
cache = TTLCache()
def fixture_page():
    digest = hashlib.sha256(("Pine Harbor Ferry Schedule\0"+FIXTURE_TEXT).encode()).hexdigest()[:12]
    return {"slice_id":f"1-{digest}", "kind":"text", "title":"Weekend departures", "tokens":len(FIXTURE_TEXT)//4, "content":FIXTURE_TEXT, "date":None, "warnings":[]}
app = FastAPI()
@app.middleware("http")
async def jsonl_log(request, call_next):
    body=await request.body(); response=await call_next(request)
    chunks=[]
    async for chunk in response.body_iterator: chunks.append(chunk)
    raw=b"".join(chunks)
    log.info(json.dumps({"path":request.url.path,"request":body.decode("utf-8","replace"),"status":response.status_code,"response":raw.decode("utf-8","replace")}, ensure_ascii=False))
    from starlette.responses import Response
    return Response(raw,status_code=response.status_code,headers=dict(response.headers),media_type=response.media_type)
def cached_page(url, account):
    page=cache.get(url,account)
    if page is None and os.getenv("FIXTURE_MODE")=="1" and url==FIXTURE_URL:
        page=fixture_page(); cache.set(url,account,page)
    return page
@app.post("/find", response_model=FindReply)
def find(req: FindRequest):
    if os.getenv("FIXTURE_MODE")!="1": return {"results":[]}
    return {"results":[Result(url=FIXTURE_URL,title="Pine Harbor Ferry Schedule",date=None,trust=.9,why="Weekend departures are listed.")]}
@app.post("/inspect", response_model=InspectReply)
def inspect(req: InspectRequest):
    page=cached_page(req.url,req.account)
    if page is None: return {"outline":[],"warnings":[]}
    return {"outline":[SliceOutline(**{k:page[k] for k in ("slice_id","kind","title","tokens")})],"warnings":page["warnings"]}
@app.post("/open", response_model=OpenReply)
def open_slice(req: OpenRequest):
    page=cached_page(req.url,req.account)
    if page and req.slice_id==page["slice_id"]: return OpenReply(**{k:page[k] for k in ("slice_id","kind","content","date","warnings")})
    return JSONResponse(status_code=404,content={"error":{"code":"not_found","message":"No such slice."}})
if __name__=="__main__":
    port=int(sys.argv[sys.argv.index("--port")+1]) if "--port" in sys.argv else int(os.getenv("PORT","8787"))
    uvicorn.run(app,host="127.0.0.1",port=port,access_log=False)
