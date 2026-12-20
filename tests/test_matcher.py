# tests/test_matcher.py
from app.rules.matcher import Rule, match_rule, matches, normalize


def R(kw: str, mode: str = "word", media: str | None = None, prio: int = 0, rid: str = "r") -> Rule:
    return Rule(rid, kw, mode, media, "the guide", "https://x", prio)


def test_normalize() -> None:
    assert normalize("  GUIDE!! 🔥 ") == "guide"
    assert normalize("Gúide, please") == "guide please"


def test_modes() -> None:
    assert matches(R("guide"), "Send me the GUIDE please 🙏")
    assert not matches(R("guide"), "guidebook")
    assert matches(R("guide", "contains"), "guidebook")
    assert matches(R("guide", "exact"), "Guide!")
    assert not matches(R("guide", "exact"), "guide pls")
    assert matches(R("free guide"), "I want the free guide")
    assert not matches(R(""), "anything")


def test_no_match_returns_none() -> None:
    assert match_rule("nice reel", "m1", [R("guide")]) is None


def test_post_specific_rule_wins() -> None:
    rules = [R("guide", rid="any"), R("guide", media="m1", rid="post")]
    assert match_rule("guide", "m1", rules).id == "post"  # type: ignore[union-attr]
    assert match_rule("guide", "m2", rules).id == "any"  # type: ignore[union-attr]


def test_priority_then_longest_keyword() -> None:
    rules = [R("guide", rid="short"), R("free guide", rid="long")]
    assert match_rule("free guide", None, rules).id == "long"  # type: ignore[union-attr]
    rules.append(R("guide", prio=5, rid="prio"))
    assert match_rule("free guide", None, rules).id == "prio"  # type: ignore[union-attr]


def test_emoji_keywords() -> None:
    clap = R("🙌", "word")
    assert matches(clap, "🙌🏻")                     # skin tone ignored
    assert matches(clap, "🙌🏽🙌🏽🙌🏽")
    assert matches(clap, "love this 🙌")
    assert not matches(clap, "🔥")
    assert not matches(clap, "nice")
    assert matches(R("🙌🏻", "word"), "🙌")         # tone in the keyword ignored too
    exact = R("🔥", "exact")
    assert matches(exact, "🔥🔥🔥") and matches(exact, " 🔥️ ")
    assert not matches(exact, "🔥 guide")
    assert matches(R("❤️", "contains"), "❤ so good")  # with or without variation selector


def test_any_emoji_keyword() -> None:
    anyr = R("{any_emoji}")
    assert matches(anyr, "🙌🏻") and matches(anyr, "🔥🔥!") and matches(anyr, "❤️")
    assert not matches(anyr, "nice 🔥") and not matches(anyr, "...") and not matches(anyr, "")


def test_specific_beats_any_emoji() -> None:
    rules = [R("{any_emoji}", rid="any"), R("🔥", rid="fire")]
    assert match_rule("🔥", None, rules).id == "fire"  # type: ignore[union-attr]
    assert match_rule("🙌", None, rules).id == "any"  # type: ignore[union-attr]
    assert match_rule("send the guide 🔥", None, [R("guide", rid="g"), R("🔥", rid="f")]) is not None
