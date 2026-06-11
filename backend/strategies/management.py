"""Strategy file management — CRUD and sandboxed execution."""

import logging
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)

router = APIRouter(tags=["strategies"])

STRATEGIES_DIR = Path(__file__).resolve().parent.parent / "strategies" / "user"
STRATEGIES_DIR.mkdir(parents=True, exist_ok=True)


@router.get("/api/strategies")
def list_strategies():
    strategies = []
    for f in sorted(STRATEGIES_DIR.glob("*.py")):
        content = f.read_text()
        desc = ""
        if '"""' in content:
            start = content.index('"""') + 3
            end = content.find('"""', start)
            if end > start:
                desc = content[start:end].strip().split("\n")[0]
        strategies.append({
            "name": f.stem,
            "filename": f.name,
            "description": desc,
            "size": f.stat().st_size,
            "modified": f.stat().st_mtime,
        })
    return {"strategies": strategies}


@router.get("/api/strategies/{name}")
def get_strategy(name: str):
    filepath = STRATEGIES_DIR / f"{name}.py"
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Strategy not found")
    return {
        "name": name,
        "filename": filepath.name,
        "content": filepath.read_text(),
    }


@router.post("/api/strategies")
def save_strategy(req: dict):
    name = req.get("name", "").strip()
    content = req.get("content", "")
    if not name:
        raise HTTPException(status_code=400, detail="Strategy name required")
    name = name.replace(".py", "").replace(" ", "_").lower()
    filepath = STRATEGIES_DIR / f"{name}.py"
    filepath.write_text(content)
    return {"status": "saved", "name": name}


@router.delete("/api/strategies/{name}")
def delete_strategy(name: str):
    filepath = STRATEGIES_DIR / f"{name}.py"
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Strategy not found")
    filepath.unlink()
    return {"status": "deleted", "name": name}


_ALLOWED_BUILTINS = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "float": float, "int": int, "len": len,
    "list": list, "map": map, "max": max, "min": min, "range": range,
    "round": round, "set": set, "sorted": sorted, "str": str, "sum": sum,
    "tuple": tuple, "zip": zip, "True": True, "False": False,
    "None": None, "print": print,
}

_BLOCKED_MODULES = frozenset({
    "os", "sys", "subprocess", "shutil", "multiprocessing",
    "ctypes", "pickle", "marshal", "importlib", "pkgutil",
    "socket", "http", "urllib", "requests", "ftplib", "smtplib",
    "sqlite3", "sqlite", "psycopg2", "duckdb",
})

_BLOCKED_FUNCTIONS = frozenset({
    "__import__", "eval", "exec", "compile", "globals", "locals",
    "vars", "dir", "getattr", "setattr", "delattr", "open",
    "input", "breakpoint",
})


_BLOCKED_ATTRIBUTES = frozenset({
    "__class__", "__bases__", "__subclasses__", "__globals__",
    "__builtins__", "__import__", "__dict__", "__code__",
    "__func__", "__self__", "__module__", "__wrapped__",
})


def _check_source_safety(source: str):
    """Reject source that imports blocked modules or calls dangerous functions.

    Also blocks attribute access to dunder names to prevent sandbox escape
    via introspection chains like [().__class__.__bases__[0].__subclasses__()].
    """
    import ast
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in _BLOCKED_MODULES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Import of '{alias.name}' is not allowed in strategies",
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in _BLOCKED_MODULES:
                raise HTTPException(
                    status_code=400,
                    detail=f"Import of '{node.module}' is not allowed in strategies",
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _BLOCKED_FUNCTIONS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Call to '{node.func.id}' is not allowed in strategies",
                )
        elif isinstance(node, ast.Attribute):
            if node.attr in _BLOCKED_ATTRIBUTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"Access to attribute '{node.attr}' is not allowed in strategies",
                )


@router.post("/api/strategies/{name}/run")
def run_strategy(name: str, stock_pool_id: str = ""):
    """Run a user Python strategy in a sandboxed environment.

    If stock_pool_id is provided, factor data is filtered to that pool's symbols.
    """
    import json
    filepath = STRATEGIES_DIR / f"{name}.py"
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Strategy not found")
    try:
        source = filepath.read_text()
        _check_source_safety(source)

        code_obj = compile(source, filepath, "exec")
        safe_globals = {
            "__builtins__": _ALLOWED_BUILTINS,
            "__name__": "strategy",
            "__doc__": None,
            "__package__": None,
            "__loader__": None,
            "__spec__": None,
        }

        import numpy as np
        safe_globals["pd"] = pd
        safe_globals["np"] = np

        local_ns: dict = {}
        exec(code_obj, safe_globals, local_ns)

        if "run" not in local_ns:
            raise HTTPException(
                status_code=400, detail="Strategy must implement run() function"
            )

        from backend.core.db import query

        rows = query("SELECT instrument, date, factor_name, factor_value FROM factor_values ORDER BY date, instrument")
        factor_data = pd.DataFrame(rows) if rows else pd.DataFrame()

        # Filter by stock pool if provided
        pool_symbols: list[str] = []
        if stock_pool_id:
            pool_rows = query("SELECT symbols FROM stock_pools WHERE id = %s", (stock_pool_id,))
            if pool_rows:
                import json
                pool_symbols = json.loads(pool_rows[0]["symbols"])
        if pool_symbols and not factor_data.empty:
            factor_data = factor_data[factor_data["instrument"].isin(pool_symbols)]

        result = local_ns["run"](factor_data, {}, {})
        return {
            "status": "success",
            "name": name,
            "description": result.get("description", ""),
            "signal_count": len(result.get("signals", [])),
            "metrics": result.get("metrics", {}),
            "signals": result.get("signals", [])[:10],
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Strategy execution error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
