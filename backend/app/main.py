"""ASTRA Explorer API.

    cd /d D:\\astra-explorer
    python -m uvicorn backend.app.main:app --port 8000 --reload

Then open http://localhost:8000/docs for the interactive API documentation.
"""

import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles

from . import db, live
from .query_types import TYPES, classify

app = FastAPI(title="ASTRA Explorer API", version="0.1.0",
              description="Replay and explore the ASTRA reproduction results (thesis, 2026).")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


def _db_call(fn, *a, **k):
    try:
        return fn(*a, **k)
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


@app.get("/api/health")
def health():
    return {"status": "ok", **_db_call(db.health)}


@app.get("/api/runs")
def runs(main_only: bool = False):
    return _db_call(db.runs, main_only)


@app.get("/api/datasets")
def datasets():
    return _db_call(db.datasets)


@app.get("/api/query-types")
def query_types(run: str | None = None, dataset: str | None = None):
    stats = _db_call(db.query_type_stats, run, dataset)
    return {"types": [{"type": t, "family": f} for t, f in TYPES], "stats": stats}


@app.get("/api/classify")
def classify_question(q: str, dataset: str = ""):
    return classify(q, dataset)


@app.get("/api/questions")
def questions(dataset: str | None = None, run: str | None = None, query_type: str | None = None,
              family: str | None = None, outcome: str | None = Query(None, pattern="^(correct|wrong)$"),
              q: str | None = None, disagree: bool = False, page: int = 1, size: int = 25):
    return _db_call(db.list_questions, dataset, run, query_type, family, outcome, q, disagree, page, size)


@app.get("/api/questions/random")
def random_question(dataset: str | None = None, query_type: str | None = None):
    uid = _db_call(db.random_uid, dataset, query_type)
    if not uid:
        raise HTTPException(404, "no question matches")
    return {"uid": uid}


@app.get("/api/questions/{uid}")
def question(uid: str, run: str | None = None):
    d = _db_call(db.question_detail, uid, run)
    if not d:
        raise HTTPException(404, f"question {uid} not found")
    return d


@app.get("/api/errors")
def get_errors(run: str, category: str | None = None, page: int = 1, size: int = 12):
    d = _db_call(db.errors, run, category, page, size)
    if d is None:
        raise HTTPException(404, f"run {run} not found")
    return d


@app.get("/api/analysis")
def get_analysis():
    return _db_call(db.analysis)


@app.get("/api/compare/pick")
def compare_pick(dataset: str | None = None):
    uid = _db_call(db.compare_pick, dataset)
    if not uid:
        raise HTTPException(404, "no disagreement found")
    return {"uid": uid}


class UploadIn(BaseModel):
    name: str
    content_b64: str


class AskIn(BaseModel):
    question: str
    upload_id: str | None = None
    uid: str | None = None          # use the table (and stored tree) of an existing question
    reuse_tree: bool = True
    also_direct: bool = True


@app.get("/api/live/status")
def live_status():
    return live.status()


@app.post("/api/live/upload")
def live_upload(body: UploadIn):
    try:
        return live.parse_upload(body.name, body.content_b64)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@app.post("/api/live/ask")
def live_ask(body: AskIn):
    grid, cached = None, None
    if body.uid:
        model = None
        try:
            model = live.live_model()
        except Exception:  # noqa: BLE001
            pass
        t = _db_call(db.table_and_tree, body.uid, model)
        if not t or not t["grid"]:
            raise HTTPException(404, "question or table not found")
        grid = t["grid"]
        cached = t["tree"] if body.reuse_tree else None
    gen = live.stream(body.question, grid=grid, upload_id=body.upload_id, cached_tree=cached, also_direct=body.also_direct)
    return StreamingResponse(gen, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/docs/{name}")
def get_doc(name: str):
    text = _db_call(db.doc, name)
    if text is None:
        raise HTTPException(404, "not found")
    return {"name": name, "content": text}


# Serve the built website (frontend/dist) from the same server in production.
DIST = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
if os.path.isdir(DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        root = os.path.realpath(DIST)
        f = os.path.realpath(os.path.join(root, path))
        ok = path and f.startswith(root + os.sep) and os.path.isfile(f)  # never serve files outside dist
        return FileResponse(f if ok else os.path.join(root, "index.html"))
