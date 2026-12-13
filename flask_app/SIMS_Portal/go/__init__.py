"""
IFRC GO: a small read-only client (client.py) and the sync that keeps linked emergencies'
GO data in the go_event_cache table (sync.py).

Rules (docs/v2/05-integrations.md §3.1):
- Link by id, cache for display. Pages read go_event_cache only; GO is called from jobs,
  and from the activation wizard's event search (cached in memory for a few minutes).
- Everything degrades: with GO_API_BASE_URL empty, or GO unreachable, callers get
  GoUnavailable / an empty cache and say so in words.
"""
