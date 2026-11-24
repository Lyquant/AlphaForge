"""Sandbox worker entrypoint.

Started as ``python -m backend.runtime.worker`` with a pickled job on stdin.
The result is written as pickle to a duplicate of stdout; fd 1 and fd 2 are
then redirected to /dev/null so library noise cannot corrupt the protocol.
"""

from __future__ import annotations

import contextlib
import os
import pickle
import sys
from typing import Any


def _main() -> int:
    try:
        job: dict[str, Any] = pickle.load(sys.stdin.buffer)
    except Exception:
        return 2

    result_out = os.fdopen(os.dup(1), "wb")
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1)
        os.dup2(null, 2)
        os.close(null)
    except OSError:
        pass

    try:
        from backend.runtime import sandbox

        sandbox._apply_limits(job.get("limits") or {})

        import datetime  # noqa: F401
        import json  # noqa: F401
        import math  # noqa: F401
        import statistics  # noqa: F401

        import numpy  # noqa: F401
        import pandas  # noqa: F401

        from backend.runtime import sdk

        sys.addaudithook(sandbox._audit_hook)
        mode = job.get("mode", "indicator")
        if mode == "describe":
            result = {"meta": sdk.describe(job["source"])}
        elif mode == "strategy":
            result = sdk.run_strategy(
                source=job["source"],
                panels=job["panels"],
                dates=job["dates"],
                symbols=job["symbols"],
                rebalance_dates=job["rebalance_dates"],
                input_values=job.get("input_values") or {},
            )
        else:
            result = sdk.run_script(
                source=job["source"],
                fields=job["fields"],
                timestamps=job["timestamps"],
                symbol=job["symbol"],
                timeframe=job["timeframe"],
                input_values=job.get("input_values") or {},
                security=job.get("security") or {},
                syminfo=job.get("syminfo") or {},
                limits=job.get("output_limits"),
            )
        payload: dict[str, Any] = {"ok": result}
    except BaseException as exc:  # noqa: BLE001 - the worker must always answer
        payload = {"error": f"{type(exc).__name__}: {exc}"[:2000]}

    try:
        result_out.write(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))
        result_out.flush()
    except Exception:
        return 3
    finally:
        with contextlib.suppress(Exception):
            result_out.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
