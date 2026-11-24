"""Experiment ledger: one row per backtest run, across projects.

AlphaForge's own runs are mapped from ``backtest_runs`` by the
``experiment_ledger_source`` view (see ``backend/core/schema.sql``) and copied
into ``experiment_ledger`` by :mod:`backend.ledger.collector`.
:mod:`backend.ledger.summary` answers the daily questions: what ran, what won,
what was concluded without out-of-sample evidence, and what is stuck.

Submodules are intentionally not re-exported: the ``-m`` entry points must see
an unimported module to avoid a double-execution warning.
"""
