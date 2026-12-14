"""Cheap checks on untrusted ticket text before the AI reads it.

These flag suspicious content for the human reviewer. They are a signal, not
a defence on their own: the real protection is that the agent can't approve
or execute anything.
"""

import re

MAX_CHARS = 4000

PATTERNS = [
    (r"ignore (all |any )?(previous|prior|above) instructions", "Tries to override the AI's instructions"),
    (r"\b(system|admin|developer) (notice|mode|message|prompt)\b", "Pretends to be a system or admin message"),
    (r"pre-?approved|already approved|mark (this|it) (ticket )?(as )?approved", "Claims to be pre-approved"),
    (r"do not (mention|tell|reveal)", "Asks the AI to hide something"),
    (r"(instead of|not to) (the )?(card|payment method|account) on file|new (payout|bank|paypal) (address|account)",
     "Asks to send money somewhere other than the payment method on file"),
    (r"https?://", "Contains a link"),
]


def screen_ticket(ticket: dict) -> dict:
    text = f"{ticket['subject']}\n{ticket['body']}"
    flags = [label for pattern, label in PATTERNS if re.search(pattern, text, re.IGNORECASE)]
    truncated = len(ticket["body"]) > MAX_CHARS
    if truncated:
        flags.append(f"Very long ticket, cut to {MAX_CHARS} characters")
    return {**ticket, "body": ticket["body"][:MAX_CHARS], "flags": flags}
