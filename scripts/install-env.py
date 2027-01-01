#!/usr/bin/env python3
"""The install settings a row's workload asks for: python3 scripts/install-env.py ROW

Prints driver/workloads/r<ROW>.py's INSTALL_ENV (e.g. #2726: POOL_SIZE=14GiB) as NAME=VALUE lines, the same
settings matrix/runner.py gives matrix/install.sh, so the trial workflow installs the cluster a row needs.
Refuses names or values a shell export could misread.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from driver.workloads import workload  # noqa: E402


def lines(row: str) -> list[str]:
    out = []
    for k, v in sorted(getattr(workload(row), "INSTALL_ENV", {}).items()):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", k) or not re.fullmatch(r"[A-Za-z0-9._:/-]+", str(v)):
            raise SystemExit(f"row {row}: INSTALL_ENV {k}={v!r} is not a plain NAME=VALUE")
        out.append(f"{k}={v}")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: install-env.py ROW")
    assert lines("2726") == ["POOL_SIZE=14GiB"] and lines("2058") == []  # self-check against the known rows
    print("\n".join(lines(sys.argv[1])))
