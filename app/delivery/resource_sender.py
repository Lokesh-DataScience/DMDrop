# app/delivery/resource_sender.py — THE ONLY code path that sends a resource.
# It checks the 24h window and the follow gate itself, so nothing upstream can bypass them.
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import asyncpg

from app.db import contacts, leads
from app.db.messages import log_message
from app.db.variants import next_variant
from app.gate.follow_gate import MAX_NUDGES, check_follow
from app.lib.logging import log
from app.lib.timefmt import now_ist
from app.meta.errors import PermanentError
from app.meta.graph_client import Messenger
from app.rules.matcher import Rule
from app.variants.render import render_button, render_text

logger = logging.getLogger("delivery")
POSTBACK_FOLLOW_CHECK = "FOLLOW_CHECK"
DEFAULT_RESOURCE_TEXT = "Here you go, {first_name}! 🎉 {resource}: {url}"
DOUBLE_TAP_S = 30
FOLLOW_LABEL = "Follow me"  # opens our profile; Instagram has no button that follows directly


@dataclass(frozen=True)
class Recipient:
    contact_id: str
    igsid: str


def follow_check_payload(rule_id: str) -> str:
    return f"{POSTBACK_FOLLOW_CHECK}:{rule_id}"


async def request_resource(pool: asyncpg.Pool, messenger: Messenger, account_id: str, who: Recipient,
                           rule: Rule, resource_text: str = DEFAULT_RESOURCE_TEXT) -> str:
    """Called on every button tap. Returns what happened: delivered | nudged | capped | outside_window | duplicate_tap."""
    if not await contacts.window_open(pool, who.contact_id):
        log(logger, "outside 24h window, waiting for the user", contact_id=who.contact_id)
        return "outside_window"

    lead = await leads.get_or_create_lead(pool, who.contact_id, rule.id)
    if lead.delivered_at and datetime.now(UTC) - lead.delivered_at < timedelta(seconds=DOUBLE_TAP_S):
        return "duplicate_tap"

    status = await check_follow(messenger, who.igsid)
    await contacts.set_profile(pool, who.contact_id, status.first_name, status.username,
                               None if status.error else status.following)

    if status.following:
        text = render_text(resource_text.replace("{url}", rule.resource_url), status.first_name, rule.resource_name)
        await messenger.send_message(who.igsid, text)
        await log_message(pool, who.contact_id, "out", "resource", text, 200)
        await leads.mark_delivered(pool, lead.id)
        await contacts.update_tags(pool, who.contact_id, ["delivered"], ["awaiting_follow", "no_follow"])
        await contacts.merge_fields(pool, who.contact_id, {
            "last_resource": rule.resource_name, "last_delivered_at": now_ist().isoformat(timespec="seconds")})
        log(logger, "resource delivered", contact_id=who.contact_id, rule_id=rule.id)
        return "delivered"

    if lead.nudge_count >= MAX_NUDGES:
        await leads.mark_no_follow(pool, lead.id)
        await contacts.update_tags(pool, who.contact_id, ["no_follow"], ["awaiting_follow"])
        log(logger, "nudge cap reached, stopping", contact_id=who.contact_id, rule_id=rule.id)
        return "capped"

    v = await next_variant(pool, account_id, rule.id, "nudge")
    body = v.body if v else "Follow me first, then tap below and I'll send {resource}."
    text = render_text(body, status.first_name, rule.resource_name)
    label = render_button(v.button_label if v else "I've followed", rule.resource_name)
    check = (label, follow_check_payload(rule.id))
    url = await messenger.profile_url()
    try:
        await messenger.send_message(who.igsid, text, check, (FOLLOW_LABEL, url) if url else None)
    except PermanentError as err:
        if url is None:
            raise
        # Nothing was delivered: send the nudge without the link button.
        log(logger, "follow link rejected, sending without it", logging.WARNING, code=err.code, error=err.message)
        await messenger.send_message(who.igsid, text, check)
    await log_message(pool, who.contact_id, "out", "nudge", text, 200, v.id if v else None)
    await leads.mark_nudged(pool, lead.id)
    await contacts.update_tags(pool, who.contact_id, ["awaiting_follow"])
    log(logger, "not following, nudged", contact_id=who.contact_id, nudge=lead.nudge_count + 1)
    return "nudged"
