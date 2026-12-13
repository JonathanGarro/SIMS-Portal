"""
The watch board: hazards that may need a SIMS response, before anyone asks.

- feeds.py: reads GDACS (and ReliefWeb disasters, when an appname is set) into plain dicts.
- service.py: upserts them into watch_event, matches them to national societies and
  SIMS emergencies, notifies members whose watch rules match an Orange or Red alert,
  and builds the admins' daily digest.
- routes.py: the /watch page and the member's watch rules.
"""
