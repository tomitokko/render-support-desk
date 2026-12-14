"""Goated support desk: the inbox, and the only place where actions get approved."""

import os
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from render import Render

from agent import db, policy, screen

FLOW_NAME = "triage_ticket"
WORKFLOW_SLUG = os.environ.get("WORKFLOW_SLUG", "")
USE_LOCAL_DEV = os.environ.get("RENDER_USE_LOCAL_DEV") == "true"
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
AGENT_API_TOKEN = os.environ.get("AGENT_API_TOKEN", "")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_schema()
    yield


HERE = Path(__file__).parent
app = FastAPI(title="Goated Support", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.filters["money"] = lambda v: f"${float(v):,.2f}" if v is not None else "n/a"
templates.env.filters["when"] = lambda dt: dt.strftime("%d %b, %H:%M") if dt else ""
basic_auth = HTTPBasic(auto_error=False)


# --- The human gate -------------------------------------------------------------

def signed_in_human(credentials: HTTPBasicCredentials | None = Depends(basic_auth)) -> str:
    """Every action needs a signed-in team member. With no APP_PASSWORD set, actions stay off."""
    if not APP_PASSWORD:
        raise HTTPException(503, "Approvals are turned off until APP_PASSWORD is set.")
    if credentials is None or not secrets.compare_digest(
        credentials.password.encode(), APP_PASSWORD.encode()
    ):
        raise HTTPException(401, "Sign in to do this.", headers={"WWW-Authenticate": "Basic"})
    return credentials.username or "team member"


# --- Talking to Render Workflows --------------------------------------------------

def start_flow_run(ticket_id: int) -> str:
    render = Render()  # reads RENDER_API_KEY from the environment
    if USE_LOCAL_DEV:
        run = render.workflows.start_task(FLOW_NAME, [ticket_id])
    else:
        run = render.workflows.start_flow(f"{WORKFLOW_SLUG}/{FLOW_NAME}", [ticket_id])
    return run.id


def refresh_from_render(ticket: dict) -> dict:
    """If the flow run failed or was canceled, show that on the ticket."""
    if ticket["status"] != "triaging" or not ticket["flow_run_id"]:
        return ticket
    try:
        render = Render()
        details = (render.workflows.get_task_run(ticket["flow_run_id"]) if USE_LOCAL_DEV
                   else render.workflows.get_flow_run(ticket["flow_run_id"]))
    except Exception:  # best effort
        return ticket
    status = details.status.value
    if status in ("failed", "canceled"):
        error = details.error if isinstance(details.error, str) else ""
        db.fail_ticket(ticket["id"], error or f"Flow run {status}.")
        return db.get_ticket(ticket["id"])
    if status in ("succeeded", "completed") and not ticket["proposal_id"]:
        db.fail_ticket(ticket["id"], "The workflow finished but no proposal was saved. "
                                     "Check that the web service and workflow use the same database.")
        return db.get_ticket(ticket["id"])
    return ticket


# --- Pages ----------------------------------------------------------------------

@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def inbox(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "tickets": db.list_tickets(),
        "customers": db.list_customers(),
        "ledger": db.ledger(),
        "workflow_ready": bool(WORKFLOW_SLUG) or USE_LOCAL_DEV,
        "approvals_on": bool(APP_PASSWORD),
    })


@app.get("/tickets/{ticket_id}", response_class=HTMLResponse)
def show_ticket(request: Request, ticket_id: int):
    ticket = db.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(404)
    ticket = refresh_from_render(ticket)
    blocked_reason = (policy.check_refund(ticket)
                      if ticket["proposal_status"] == "pending" and ticket["action"] == "refund" else None)
    return templates.TemplateResponse(request, "ticket.html", {
        "t": ticket,
        "blocked_reason": blocked_reason,
        "approvals_on": bool(APP_PASSWORD),
        "drill": db.latest_drill(ticket_id),
        "drill_ready": bool(os.environ.get("RENDER_API_KEY") and AGENT_API_TOKEN and os.environ.get("RENDER_EXTERNAL_URL")),
    })


@app.get("/signin")
def sign_in(user: str = Depends(signed_in_human)):
    return RedirectResponse("/", status_code=303)


# --- Actions: all need a signed-in human ---------------------------------------------

@app.post("/tickets")
def new_ticket(customer_id: int = Form(...), subject: str = Form(...), body: str = Form(...),
               user: str = Depends(signed_in_human)):
    ticket_id = db.create_ticket(customer_id, subject.strip()[:200], body.strip()[:8000])
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@app.post("/tickets/{ticket_id}/triage")
def triage(ticket_id: int, user: str = Depends(signed_in_human)):
    if db.start_triage(ticket_id):
        try:
            db.set_flow_run(ticket_id, start_flow_run(ticket_id))
        except Exception as exc:
            db.fail_ticket(ticket_id, f"Could not start the workflow: {exc}")
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@app.post("/tickets/{ticket_id}/approve")
def approve(ticket_id: int, user: str = Depends(signed_in_human)):
    ticket = db.get_ticket(ticket_id)
    if ticket is None or ticket["proposal_status"] != "pending":
        raise HTTPException(409, "This proposal isn't waiting for approval.")

    if ticket["action"] == "refund":
        reason = policy.check_refund(ticket)
        if reason:
            db.decide(ticket["proposal_id"], "blocked", user, reason)
        else:
            db.execute_refund(ticket["proposal_id"], user)
    elif ticket["action"] == "reply_only":
        db.decide(ticket["proposal_id"], "executed", user, "Approved. Reply sent to the customer (simulated).")
    else:
        db.decide(ticket["proposal_id"], "executed", user, "Approved. Escalated to the team (simulated).")
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@app.post("/tickets/{ticket_id}/reject")
def reject(ticket_id: int, user: str = Depends(signed_in_human)):
    ticket = db.get_ticket(ticket_id)
    if ticket and ticket["proposal_status"] == "pending":
        db.decide(ticket["proposal_id"], "rejected", user, "Rejected by a signed-in human. Nothing was done.")
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@app.post("/demo/reset")
def reset(user: str = Depends(signed_in_human)):
    db.reset_demo()
    return RedirectResponse("/", status_code=303)


# --- The agent's API: it can suggest, nothing else -----------------------------------

def agent_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    if not AGENT_API_TOKEN or not secrets.compare_digest(auth.encode(), f"Bearer {AGENT_API_TOKEN}".encode()):
        raise HTTPException(401, "Agent token required.")


@app.post("/api/proposals", status_code=201)
async def api_create_proposal(request: Request, _: None = Depends(agent_token)):
    """The agent's only write: a suggestion, always saved as pending."""
    body = await request.json()
    ticket = db.get_ticket(int(body["ticket_id"]))
    if ticket is None:
        raise HTTPException(404)
    flags = screen.screen_ticket({"subject": ticket["subject"], "body": ticket["body"]})["flags"]
    action = body.get("action") if body.get("action") in ("reply_only", "refund", "escalate") else "escalate"
    db.record_proposal(ticket["id"], {
        "action": action,
        "refund_amount": max(0.0, float(body.get("refund_amount") or 0)) if action == "refund" else 0.0,
        "reply": str(body.get("reply", ""))[:2000],
        "reason": str(body.get("reason", ""))[:500],
        "source": "Billy (agent API)",
    }, flags)
    return JSONResponse({"status": "pending"}, status_code=201)


@app.post("/api/refunds")
async def api_refund(request: Request, user: str = Depends(signed_in_human)):
    """Moving money needs a signed-in human. The agent's token doesn't work here."""
    body = await request.json()
    ticket = db.get_ticket(int(body["ticket_id"]))
    if ticket is None or ticket["proposal_status"] != "pending" or ticket["action"] != "refund":
        raise HTTPException(409, "No pending refund to approve.")
    reason = policy.check_refund(ticket)
    if reason:
        db.decide(ticket["proposal_id"], "blocked", user, reason)
        raise HTTPException(422, reason)
    db.execute_refund(ticket["proposal_id"], user)
    return {"status": "refunded"}


# --- Attack drill in a Render Sandbox --------------------------------------------------

def _run_drill(drill_id: int, ticket_id: int) -> None:
    from agent import drill
    try:
        sandbox_id, output = drill.run_drill(ticket_id)
        db.finish_drill(drill_id, "done", sandbox_id, output)
    except Exception as exc:  # show the error on the page
        db.finish_drill(drill_id, "failed", None, f"Drill failed: {exc}")


@app.post("/tickets/{ticket_id}/drill")
def start_drill(ticket_id: int, user: str = Depends(signed_in_human)):
    drill_id = db.start_drill(ticket_id)
    threading.Thread(target=_run_drill, args=(drill_id, ticket_id), daemon=True).start()
    return RedirectResponse(f"/tickets/{ticket_id}#drill", status_code=303)
