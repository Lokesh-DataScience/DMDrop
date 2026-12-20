# app/gate/follow_gate.py — reads is_user_follow_business live. Missing field or API error => not following (fail closed).
# Not following: rotating nudge, nudge_count += 1, tag awaiting_follow; at 3 => tag no_follow and stop.
