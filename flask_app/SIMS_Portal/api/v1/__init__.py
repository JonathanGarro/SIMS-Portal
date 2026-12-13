"""Versioned JSON API, /api/v1. See docs/v2/03-frontend-architecture.md §5 and /api/v1/docs."""
from SIMS_Portal.api.v1.blueprint import api_v1
from SIMS_Portal.api.v1 import routes  # noqa: F401  (registers the views on api_v1)
from SIMS_Portal.api.v1 import requests  # noqa: F401,E402  (requests: docs/v2/11-requests.md)

__all__ = ['api_v1']
