# app/rules/matcher.py — pure: (comment text, media id, rules) -> best rule or None.
import re
import unicodedata
from dataclasses import dataclass

_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Rule:
    id: str
    keyword: str
    match_mode: str          # exact | contains | word
    media_id: str | None     # None = any post
    resource_name: str
    resource_url: str
    priority: int = 0
    tags: tuple[str, ...] = ()  # added to the contact when this rule matches


def normalize(text: str) -> str:
    """Casefold, strip accents, emoji and punctuation, collapse spaces. 'Guide!! 🔥' -> 'guide'."""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = _NON_WORD.sub(" ", t.casefold())
    return _SPACES.sub(" ", t).strip()


def matches(rule: Rule, text: str) -> bool:
    kw, body = normalize(rule.keyword), normalize(text)
    if not kw:
        return False
    if rule.match_mode == "exact":
        return body == kw
    if rule.match_mode == "word":
        return f" {kw} " in f" {body} "
    return kw in body  # contains


def match_rule(text: str, media_id: str | None, rules: list[Rule]) -> Rule | None:
    """Post-specific rules beat any-post rules, then higher priority, then longer keyword."""
    hits = [r for r in rules if (r.media_id is None or r.media_id == media_id) and matches(r, text)]
    if not hits:
        return None
    return max(hits, key=lambda r: (r.media_id is not None, r.priority, len(normalize(r.keyword))))
