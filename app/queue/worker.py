# app/queue/worker.py — claim_events() batch, route by type, mark done/failed with backoff.
# Ignores events authored by our own IG account (prevents reply loops).
# drain_once(): one batch. run_forever(): loop with a short sleep, for long-running hosts.
