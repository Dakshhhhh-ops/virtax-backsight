"""Finalized (.jsonl.gz) trials are moved by voiding and read by the summary like plain ones."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]

from matrix import runner  # noqa: E402
from store import history  # noqa: E402

RECS = [{"src": "driver", "op": "create", "machine": "m", "args": {"lineage": "L0"}, "rt": 0.0, "id": "r0"},
        {"src": "probe", "kind": "heartbeat", "machine": "m", "lineage": "L0", "seq": 1, "rt": 0.1, "id": "r1"}]


def _trial(root, seed):
    path = history.history_path(root, "2058", "P", "0.1.20", seed)
    history.write_history(path, RECS)
    gz = history.finalize(path)
    with open(history.verdict_path(gz), "w", encoding="utf-8") as f:
        json.dump({"harness_error": None, "violations": []}, f)
    return gz


def test_void_block_moves_finalized_trials(tmp_path):
    root = str(tmp_path)
    gz = _trial(root, 7)
    dst = runner.void_block({"row": "2058", "arm": "P", "release": "0.1.20", "block": 0, "seeds": [7]}, root=root)
    assert not os.path.exists(gz) and sorted(os.listdir(dst)) == ["7.jsonl.gz", "7.verdict.json"]


def test_summary_reads_finalized_trials(tmp_path, capsys):
    import summarize

    root = str(tmp_path)
    _trial(root, 7)
    summarize.main([root])
    assert "7.jsonl.gz: 2 records" in capsys.readouterr().out
