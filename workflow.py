"""Render Workflows definitions for the support agent.

The agent only *proposes*. It reads a ticket, asks Claude what to do, and saves
that suggestion as pending. It can't approve anything or move money: that code
lives in the web app and needs a signed-in human.

On Render:   python workflow.py
Locally:     render workflows dev -- python workflow.py
"""

import logging

from render import FlowContext, Retry, TaskContext, Workflows
from render.client.errors import StepError

from agent import db, propose, screen

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("support-agent")

app = Workflows()


# --- Task: runs on its own instance, with its own retries ---------------------

@app.task(retry=Retry(max_retries=3, wait_duration_ms=2000, backoff_scaling=2), timeout_seconds=180)
def draft_proposal(ctx: TaskContext, ticket: dict) -> dict:
    """Ask Claude to suggest an action for one ticket. No tools, no payment access."""
    log.info("[draft_proposal] ticket #%s: asking the AI for a suggestion", ticket["id"])
    proposal = propose.propose(ticket)
    log.info("[draft_proposal] ticket #%s: AI suggests %s", ticket["id"], proposal["action"])
    return proposal


# --- The flow: a durable sequence of steps and task runs ----------------------

@app.flow(timeout_seconds=900)
async def triage_ticket(ctx: FlowContext, ticket_id: int) -> dict:
    # Work inside ctx.step() and ctx.invoke() runs once: Render records the
    # result, so if this instance is interrupted, finished steps aren't redone.
    log.info("[flow] ticket #%s: triage started", ticket_id)

    # 1. Read only the fields the agent needs (no payment details).
    ticket = await ctx.step("load_ticket", db.ticket_for_agent, ticket_id)

    # 2. Check the untrusted text and flag anything suspicious for the reviewer.
    screened = await ctx.step("screen_input", screen.screen_ticket, ticket)
    if screened["flags"]:
        log.warning("[flow] ticket #%s: flagged: %s", ticket_id, "; ".join(screened["flags"]))

    # 3. Ask the AI for a suggestion. If it keeps failing, fall back to simple rules.
    try:
        proposal = await ctx.invoke(draft_proposal, screened)
    except StepError:
        log.warning("[flow] ticket #%s: AI failed after all retries, using simple rules", ticket_id)
        proposal = await ctx.step("rules_fallback", propose.rule_based, screened)

    # 4. Save it as PENDING. The agent can't set any other status.
    await ctx.step("record_pending", db.record_proposal, ticket_id, proposal, screened["flags"])

    log.info("[flow] ticket #%s: proposal saved as pending, waiting for a human", ticket_id)
    return {"ticket_id": ticket_id, "action": proposal["action"], "status": "pending"}


if __name__ == "__main__":
    app.start()
