"""AlphaForge CLI — agent-facing command line interface.

Usage:
    af factor list --pool=hs300
    af task list --status=running
    af system health
    af data sync --frequency=daily
    af auth login --user=admin --password=xxx
"""

import typer

from afcli import cmd_factor, cmd_task, cmd_system, cmd_training
from afcli import cmd_data, cmd_paper, cmd_live
from afcli import cmd_strategy, cmd_ml, cmd_auth

app = typer.Typer(
    name="af",
    help="AlphaForge CLI — 100% mirror of frontend features for agent use",
    add_completion=False,
)

# ── Command groups ──

app.add_typer(cmd_factor.app, name="factor")
app.add_typer(cmd_factor.factor_pools_app, name="factor-pools")
app.add_typer(cmd_factor.presets_app, name="presets")
app.add_typer(cmd_factor.favorites_app, name="favorites")
app.add_typer(cmd_factor.notes_app, name="notes")
app.add_typer(cmd_factor.analysis_jobs_app, name="analysis-jobs")

app.add_typer(cmd_task.app, name="task")

app.add_typer(cmd_system.app, name="system")

app.add_typer(cmd_training.app, name="training")

app.add_typer(cmd_data.app, name="data")
app.add_typer(cmd_data.pools_app, name="data-pools")

app.add_typer(cmd_paper.app, name="paper")

app.add_typer(cmd_live.app, name="live")

app.add_typer(cmd_strategy.app, name="strategy")

app.add_typer(cmd_ml.app, name="ml")

app.add_typer(cmd_auth.app, name="auth")


if __name__ == "__main__":
    app()
