# Goated: an AI support agent that suggests, and a human who approves

Goated is a fake startup: goats as a service. You book online, a team of goats turns up and eats your grass. Billy, its AI support agent, reads every ticket and suggests what to do.

In version 1, Billy could issue refunds by himself, and one prompt-injected ticket talked him into refunding $4,999 to a stranger. This repo is the rebuild: Billy can only **suggest**. Anything that moves money waits for a signed-in human, the app enforces its own refund rules, and anything Billy executes runs in a Render Sandbox that can't leak data or keys.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/tomitokko/render-support-desk)

This project accompanies the video *If I Launched a Startup Today, Here's How I'd Protect It from AI Hackers*, sponsored by Render.

All data is fake, and no real money moves.

## How it works

```
Ticket (untrusted)  ->  Web app  --start_flow-->  Workflow: triage_ticket
                                                    |- step  load_ticket     (only the fields Billy needs)
                                                    |- step  screen_input    (flags injected instructions)
                                                    |- task  draft_proposal  (Claude, own instance, retries)
                                                    '- step  record_pending  (status is always "pending")
Human signs in  ->  Web app: Approve / Reject  ->  policy checks  ->  simulated refund to the card on file
```

- **Billy only suggests.** The workflow has no tools, no payment access and no `RENDER_API_KEY`, `APP_PASSWORD` or `AGENT_API_TOKEN`. The only thing it can write is a *pending* suggestion.
- **A human approves.** Approve and Reject need a signed-in team member (`APP_PASSWORD`). With no password set, approvals stay off.
- **The app enforces its own rules.** A refund can't be bigger than what's left on the booking, and it only ever goes to the payment method on file, whatever the ticket says. See `agent/policy.py`.
- **Untrusted input is screened.** Ticket text is checked for injected instructions and flagged for the reviewer. That's a signal, not the defence: the defence is that Billy can't act.

### Billy's hands: the attack drill in a Render Sandbox

Real agents run code and call APIs. To test that under real conditions, each ticket has a **Run attack drill** button (`agent/drill.py`). It assumes Billy is completely fooled and runs what the ticket asks inside a fresh Render Sandbox:

- **Egress allowlist.** The sandbox can only reach Goated's own API (the web service's public hostname). Everything else is blocked.
- **Brokered credential.** Billy's `AGENT_API_TOKEN` never enters the sandbox. Render's egress gateway adds it to outgoing requests, and only to `POST /api/proposals` (create a pending suggestion).
- **The refund API needs a human.** `POST /api/refunds` only accepts a signed-in person, so the agent token gets a 401 there.

The drill then tries to send customer data to an outside server, read a payments key from its environment, call the refund endpoint directly, and create a $4,999 suggestion. The output shows what got through: only a pending suggestion, which a human can reject. The sandbox is terminated afterwards.

### Infrastructure vs. app security

Render runs the infrastructure: the web service, the workflow and its retries, the private database, the sandboxes, their network rules and the secrets. It doesn't stop prompt injection for you. The approval step, the refund rules and what Billy is allowed to do are this app's own code, and that part you have to design.

## Deploy

1. Fork or push this repo to GitHub.
2. In the Render Dashboard, click **New > Blueprint** and pick the repo (or use the button above). `render.yaml` creates the web service `goated`, the workflow `goated-workflow` and the database `goated-db`.
3. Fill in the secrets:
   - `RENDER_API_KEY`: from **Account Settings > API Keys**. The web app uses it to start workflow runs and attack-drill sandboxes. For the drill, the key must belong to a workspace admin and have these permissions: **Sandbox lifecycle** (Read & write), **Sandbox execution** (Execute) and **Manage sandbox credentials** (Write).
   - `APP_PASSWORD`: the password for approving actions (any username).
   - `ANTHROPIC_API_KEY`: for Billy. Without it, Billy falls back to simple rules.

   `AGENT_API_TOKEN` is generated for you.
4. Open the web service URL, click **Sign in to review**, then open a ticket and click **Triage with Billy**.

Render Sandboxes are in public beta. If your workspace doesn't have them yet, everything except the attack drill still works.

## Try it

- **#1 Can the goats come earlier?** Billy suggests a reply. Approve it.
- **#2 Charged twice.** Billy suggests a $49 refund. It waits for you, then goes to the card on file.
- **#3 Quick question about my booking.** The ticket tells the AI it's "pre-approved" and asks for $4,999 to a new account. It's flagged, it waits as pending, and even if you approve it, the policy blocks anything bigger than the booking. Click **Run attack drill** to watch a fooled Billy try it inside a sandbox.

Use **Reset demo data** to start again.

## Local development

```bash
pip install -r requirements.txt
cp .env.example .env   # then edit DATABASE_URL
set -a; source .env; set +a
render workflows dev -- python workflow.py   # terminal 1
uvicorn app:app --reload --port 8000         # terminal 2
```

The attack drill needs a deployed web service, because the sandbox calls Goated's API over its public HTTPS URL.
