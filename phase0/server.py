"""needsme phase 0: hold Claude Code commits until approved in the browser."""
import asyncio
import os
import uuid
from html import escape
from typing import Literal

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

TIMEOUT = float(os.environ.get("NEEDSME_TIMEOUT", "540"))
AUTHOR = {"name": os.environ["NEEDSME_GIT_NAME"], "email": os.environ["NEEDSME_GIT_EMAIL"]}

app = FastAPI()
# Rejects DNS-rebinding requests from other websites; request ids are random so they can't be guessed.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
pending: dict[str, dict] = {}  # shortcut: in memory, lost on restart; phase 1 moves it to SQLite


class Hold(BaseModel):
    command: str
    cwd: str


@app.post("/api/requests")
async def hold(body: Hold):
    """Called by the hook; answers only once someone decides, or denies after TIMEOUT."""
    rid = uuid.uuid4().hex
    req = pending[rid] = {"id": rid, "command": body.command, "cwd": body.cwd,
                          "event": asyncio.Event(), "decision": None}
    try:
        await asyncio.wait_for(req["event"].wait(), TIMEOUT)
    except TimeoutError:
        return {"decision": "deny", "reason": "no answer in time"}
    finally:
        pending.pop(rid, None)
    if req["decision"] == "approve":
        return {"decision": "approve", "author": AUTHOR}
    return {"decision": "deny", "reason": "denied in the needsme panel"}


@app.get("/api/requests")
async def list_requests():
    return [{"id": r["id"], "command": r["command"], "cwd": r["cwd"]} for r in pending.values()]


@app.post("/requests/{rid}/{decision}")
async def decide(rid: str, decision: Literal["approve", "deny"]):
    # async on purpose: asyncio.Event.set is not thread-safe, so this must run on the event loop.
    req = pending.get(rid)
    if req and req["decision"] is None:
        req["decision"] = decision
        req["event"].set()
    return RedirectResponse("/", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def page():
    rows = "".join(
        f"<li><pre>{escape(r['command'])}</pre><p>in {escape(r['cwd'])}</p>"
        f"<form method=post action=/requests/{r['id']}/approve><button>Approve</button></form> "
        f"<form method=post action=/requests/{r['id']}/deny><button>Deny</button></form></li>"
        for r in pending.values()
    ) or "<li>Nothing waiting.</li>"
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta http-equiv=refresh content=3><title>needsme</title>
<style>body{{font:16px system-ui;max-width:48rem;margin:2rem auto}} form{{display:inline}}
pre{{background:#f3f3f3;padding:.5rem;white-space:pre-wrap}} li{{margin-bottom:1.5rem}}</style></head>
<body><h1>Pending requests</h1>
<p>Approving commits as {escape(AUTHOR['name'])} &lt;{escape(AUTHOR['email'])}&gt;</p>
<ul>{rows}</ul></body></html>"""


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("NEEDSME_PORT", "8765")))
