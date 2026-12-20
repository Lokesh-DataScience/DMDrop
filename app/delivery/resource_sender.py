# app/delivery/resource_sender.py — THE ONLY code path that sends a resource.
# Always: check the 24h window, call follow_gate itself, then send, tag delivered, upsert lead. Flows cannot bypass it.
