import json, logging, os, sys
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from models import CONTRACT, FindReply, FindRequest, InspectReply, InspectRequest, OpenReply, OpenRequest, Result, SliceOutline
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent-search")
FIXTURE_URL = "https://pine-harbor.example/ferry"
FIXTURE_TEXT = "Pine Harbor Ferry Schedule\nWeekend departures\nSaturday and Sunday: 09:00 and 14:00."
SLICE_ID = "pine-harbor-weekend-1"
app = FastAPI()
@app.middleware("http")
async def jsonl_log(request, call_next):
    body = await request.body()
    response = await call_next(request)
    log.info(json.dumps({"path": request.url.path, "request": body.decode("utf-8", "replace"), "status": response.status_code}))
    return response
def check_contract(contract: str):
    if contract != CONTRACT:
        raise HTTPException(400, detail={"code": "invalid_contract", "message": "Unsupported contract."})
@app.post("/find", response_model=FindReply)
def find(req: FindRequest):
    check_contract(req.contract)
    if os.getenv("FIXTURE_MODE") != "1": return {"results": []}
    return {"results": [Result(url=FIXTURE_URL, title="Pine Harbor Ferry Schedule", date=None, trust=0.9, why="Weekend departures are listed.")]}
@app.post("/inspect", response_model=InspectReply)
def inspect(req: InspectRequest):
    check_contract(req.contract)
    if os.getenv("FIXTURE_MODE") != "1" or req.url != FIXTURE_URL: return {"outline": [], "warnings": []}
    return {"outline": [SliceOutline(slice_id=SLICE_ID, kind="text", title="Weekend departures", tokens=len(FIXTURE_TEXT)//4)], "warnings": []}
@app.post("/open", response_model=OpenReply)
def open_slice(req: OpenRequest):
    check_contract(req.contract)
    if os.getenv("FIXTURE_MODE") == "1" and req.url == FIXTURE_URL and req.slice_id == SLICE_ID:
        return OpenReply(slice_id=SLICE_ID, kind="text", content=FIXTURE_TEXT, date=None, warnings=[])
    raise HTTPException(404, detail={"code": "not_found", "message": "No such slice."})
@app.exception_handler(HTTPException)
async def errors(request, exc):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code":"not_found", "message":str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": detail})
if __name__ == "__main__":
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8787
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)
