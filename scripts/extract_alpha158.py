"""Regenerate `backend/factors/seed.py` from Qlib's Alpha158 handler.

Alpha158's expressions live in `qlib.contrib.data.handler.Alpha158` and are only
reachable through `get_feature_config()`, which is an instance method. Constructing
the handler runs `DataHandlerLP.setup_data()` and loads the whole feature matrix,
so `setup_data` is stubbed out first — patching `DataHandler.setup_data` is not
enough, because `DataHandlerLP` overrides it and that override is what runs.

Run:  /Users/lx/quant/Qlib/.venv/bin/python scripts/extract_alpha158.py
"""

import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "backend" / "factors" / "seed.py"


def extract() -> list[tuple[str, str]]:
    from qlib.contrib.data.handler import Alpha158
    from qlib.data.dataset.handler import DataHandlerLP

    original = DataHandlerLP.setup_data
    DataHandlerLP.setup_data = lambda self, **kw: None
    try:
        fields, names = Alpha158().get_feature_config()
    finally:
        DataHandlerLP.setup_data = original

    if len(fields) != len(names):
        raise SystemExit(f"unexpected shapes: {len(fields)} fields vs {len(names)} names")
    return list(zip(names, fields))


def main():
    pairs = extract()
    fields_used = sorted({m for _, f in pairs for m in re.findall(r"\$([a-z_]+)", f)})
    print(f"{len(pairs)} expressions; fields used: {fields_used}")

    body = [
        '    ("%s", "%s"),' % (n, f.replace('"', '\\"')) for n, f in pairs
    ]
    lines = OUT.read_text().splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if "ALPHA158_FACTORS" in l)
        end = next(i for i in range(start + 1, len(lines)) if lines[i].rstrip() == "]")
    except StopIteration:
        raise SystemExit("could not locate ALPHA158_FACTORS in seed.py")

    OUT.write_text("\n".join(lines[: start + 1] + body + lines[end:]) + "\n")
    print(f"updated {OUT} ({end - start - 1} -> {len(body)} entries)")


if __name__ == "__main__":
    main()
