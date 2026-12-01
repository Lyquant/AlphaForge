"""Factor API entry point — assembles all sub-routers.

Modules:
- routes_core.py:       factor CRUD, register, detail, submission workflow
- routes_management.py: filter presets, favorites, change log
- routes_ingest.py:     batch register + IC push (cross-project ingest)
- routes_monitoring.py: IC drift monitoring, alerts, schedules
- routes_compare.py:    cross-factor correlation, comparison, BH significance
- routes_notifications.py: notification feed

All sub-routers use APIRouter() with no prefix. The parent router provides
the /api/factor prefix.

Ordering matters: routes_ingest and routes_monitoring must be included
before routes_core, whose `/{factor_name}` catch-all would otherwise swallow
their paths.
"""

import logging

from fastapi import APIRouter

from backend.factors import (
    routes_analysis,
    routes_compare,
    routes_compute,
    routes_core,
    routes_ingest,
    routes_management,
    routes_mining,
    routes_monitoring,
    routes_notifications,
    routes_pools,
    routes_screen,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factor", tags=["factor"])

_sub_routers = [
    routes_ingest,        # /batch, /{factor_name}/ic
    routes_monitoring,    # /monitoring, /monitoring/*
    routes_management,    # /filter-presets, /favorites, /{factor_name}/change-log
    routes_notifications, # /notifications
    routes_analysis,      # /analysis, /{factor_name}/decay-history
    routes_compute,       # /compute, /compute/single, /compute/progress
    routes_pools,         # /pools, /pools/* — before the /{factor_name} catch-all
    routes_mining,        # /mining/runs — before the /{factor_name} catch-all
    routes_screen,        # /screen — before the /{factor_name} catch-all
    routes_compare,       # /compare, /correlation, /significance — before the catch-all
    routes_core,          # CRUD and the /{factor_name} catch-all — must be last
]

for sub in _sub_routers:
    router.include_router(sub.router)
