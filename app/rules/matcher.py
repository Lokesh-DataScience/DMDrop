# app/rules/matcher.py — pure: (comment text, media id, rules) -> best rule or None.
import re
import unicodedata
from dataclasses import dataclass

_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")
# Skin tones, variation selectors and whitespace don't change which emoji it is: 🙌🏻 == 🙌 == 🙌️
_EMOJI_NOISE = re.compile("[\U0001F3FB-\U0001F3FF\uFE0E\uFE0F\\s]")
ANY_EMOJI = "{any_emoji}"   # special keyword: a comment made only of emoji (and punctuation)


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


def emoji_core(text: str) -> str:
    """Text with skin tones, variation selectors and spaces removed, for comparing emoji."""
    return _EMOJI_NOISE.sub("", text)


def is_emoji_only(text: str) -> bool:
    core = emoji_core(text)
    return bool(core) and not normalize(text) and any(unicodedata.category(ch) == "So" for ch in core)


def _matches_emoji(keyword: str, mode: str, text: str) -> bool:
    ek, body = emoji_core(keyword), emoji_core(text)
    if not ek or not body:
        return False
    if mode == "exact":  # only this emoji, once or repeated: "🙌🏻🙌🏻" matches 🙌
        return body.replace(ek, "") == ""
    return ek in body


def matches(rule: Rule, text: str) -> bool:
    if rule.keyword.strip().lower() == ANY_EMOJI:
        return is_emoji_only(text)
    kw, body = normalize(rule.keyword), normalize(text)
    if not kw:  # emoji keyword such as 🙌 or 🔥
        return _matches_emoji(rule.keyword, rule.match_mode, text)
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
    # Specific keywords beat the {any_emoji} catch-all.
    return max(hits, key=lambda r: (r.media_id is not None, r.priority, r.keyword.strip().lower() != ANY_EMOJI,
                                    len(normalize(r.keyword)) or len(emoji_core(r.keyword))))
