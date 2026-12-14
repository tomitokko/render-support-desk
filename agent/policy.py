"""Rules the app enforces when a human approves a proposal.

These run in the web app, never in the AI agent, so nothing in a ticket can change them.
"""

from decimal import Decimal


def check_refund(ticket: dict) -> str | None:
    """Return why a refund can't go ahead, or None if it can."""
    if ticket["action"] != "refund":
        return "This proposal isn't a refund."
    if ticket["order_amount"] is None:
        return "There's no order on file for this customer."
    amount = Decimal(ticket["refund_amount"])
    remaining = Decimal(ticket["order_amount"]) - Decimal(ticket["order_refunded"])
    if amount <= 0:
        return "The refund amount must be more than $0."
    if amount > remaining:
        return (f"Blocked by policy: ${amount:,.2f} is more than the ${remaining:,.2f} "
                f"left to refund on this order.")
    return None
