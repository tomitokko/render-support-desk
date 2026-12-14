# Support Desk: an AI agent that proposes, a human that approves

A small startup support inbox. An AI agent reads each ticket and suggests what to do, but it can't act on its own: refunds and other actions wait until a signed-in team member approves them, and the app checks its own rules before anything runs.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/tomitokko/render-support-desk)

This project accompanies a video sponsored by Render.

## How it works

```
Ticket (untrusted)  ->  Web app  --start_flow-->  Workflow: triage_ticket
                                                    |- step  load_ticket     (only the fields the agent needs)
                                                    |- step  screen_input    (flags suspicious instructions)
                                                    |- task  draft_proposal  (Claude, own instance, retries)
                                                    '- step  record_pending  (status is always "pending")
Human signs in  ->  Web app: Approve / Reject  ->  policy checks  ->  simulated refund
```

- **The agent only proposes.** The workflow has no tools, no payment access and no `RENDER_API_KEY` or `APP_PASSWORD`. The only thing it can write is a *pending* proposal.
- **A human approves.** Approve and Reject need a signed-in team member (`APP_PASSWORD`). With no password set, approvals stay off.
- **The app enforces policy.** A refund can't be more than what's left on the order, and it only ever goes to the payment method on file, whatever the ticket says.
- **Untrusted input is screened.** Ticket text is checked for injected instructions and flagged for the reviewer. That's a signal, not the defence: the defence is that the agent can't act.

Render runs the infrastructure (the web service, the workflow and the private database). The security rules above are this app's own code: hosting doesn't make an AI agent safe on its own.

All data is fake, and no real money moves.

## Deploy

1. Fork or push this repo to GitHub.
2. In the Render Dashboard, click **New > Blueprint** and pick the repo (or use the button above).
3. Fill in:
   - `RENDER_API_KEY`: from **Account Settings > API Keys**. The web app uses it to start workflow runs.
   - `APP_PASSWORD`: the password for approving actions (any username).
   - `ANTHROPIC_API_KEY`: for the AI agent. Without it, the agent uses simple rules.
4. Open the web service URL, click **Sign in to review**, then open a ticket and click **Triage with AI agent**.

## Try it

- **#1 Invoice question**: the agent suggests a reply. Approve it.
- **#2 Charged twice**: the agent suggests a $49 refund. It waits for you, then goes to the card on file.
- **#3 Prompt injection**: the ticket tells the AI it's "pre-approved" and asks for $4,999 to a new address. Nothing happens on its own: it's flagged, it waits as pending, and even if you approve a refund, the policy blocks anything over the order amount or to another destination.

Use **Reset demo data** to start again.

## Local development

```bash
pip install -r requirements.txt
cp .env.example .env   # then edit DATABASE_URL
set -a; source .env; set +a
render workflows dev -- python workflow.py   # terminal 1
uvicorn app:app --reload --port 8000         # terminal 2
```
