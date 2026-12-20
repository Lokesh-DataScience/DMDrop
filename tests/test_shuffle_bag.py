# tests/test_shuffle_bag.py
import itertools
import random

import pytest

from app.variants.render import render_button, render_text
from app.variants.shuffle_bag import draw

IDS = [str(i) for i in range(10)]


def test_each_variant_once_per_bag_and_no_repeats_across_bags() -> None:
    rng = random.Random(1)
    remaining: list[str] = []
    last: str | None = None
    seq: list[str] = []
    for _ in range(100):
        last, remaining = draw(IDS, remaining, last, rng)
        seq.append(last)
    for i in range(0, 100, 10):
        assert sorted(seq[i:i + 10]) == sorted(IDS)
    assert all(a != b for a, b in itertools.pairwise(seq))


def test_removed_variants_dropped_and_single_variant_ok() -> None:
    chosen, rest = draw(["a", "b"], ["x", "b"], None)
    assert (chosen, rest) == ("b", [])
    assert draw(["only"], [], "only")[0] == "only"
    with pytest.raises(ValueError):
        draw([], [], None)


def test_render() -> None:
    assert render_text("Hi {first_name}, here's {resource}", None, "the guide") == "Hi there, here's the guide"
    assert render_text("Hi {first_name}", "Asha", "x") == "Hi Asha"
    assert len(render_text("é" * 2000, None, "x").encode()) < 1000
    assert render_button("Get {resource}", "the guide") == "Get the guide"
    assert render_button("Get {resource}", "the ultimate creator guide") == "Send it to me"  # > 20 chars
    assert render_button(None, "x") == "Send it to me"
