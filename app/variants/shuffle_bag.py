# app/variants/shuffle_bag.py — pure shuffle-bag: draw from remaining, reshuffle when empty, never repeat last.
import random


def draw(all_ids: list[str], remaining: list[str], last: str | None,
         rng: random.Random | None = None) -> tuple[str, list[str]]:
    """Returns (chosen id, new remaining). Ids no longer in all_ids are dropped from the bag."""
    if not all_ids:
        raise ValueError("no variants")
    r = rng or random.Random()
    valid = set(all_ids)
    bag = [v for v in remaining if v in valid]
    if not bag:
        bag = list(all_ids)
        r.shuffle(bag)
        # Fresh bag: never start with the variant we just sent.
        if len(bag) > 1 and bag[0] == last:
            swap = r.randrange(1, len(bag))
            bag[0], bag[swap] = bag[swap], bag[0]
    return bag[0], bag[1:]
