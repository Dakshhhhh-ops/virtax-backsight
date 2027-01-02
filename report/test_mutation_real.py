"""report/mutation_real.py: bases are clean Stage 1 F-arm histories, every mutator is applied, nothing is hidden."""
import json
import os
import shutil
import sys

import pytest

from report import mutation_real as MR
from report.tables import ROOT
from store import history as H

sys.path.insert(0, os.path.join(ROOT, "tests"))
from reference_model import full_history, load_params  # noqa: E402


@pytest.fixture
def root(tmp_path):
    shutil.copytree(os.path.join(ROOT, "prereg"), tmp_path / "prereg")
    (tmp_path / "prereg" / "s1.yaml").write_text("rows: ['#2051']\nn: 50\n")
    return str(tmp_path)


def _trial(root, seed, violations=()):
    d = os.path.join(root, "results", "raw", "2051", "F", "0.1.22")
    os.makedirs(d, exist_ok=True)
    h, env = full_history(seed, load_params())
    path = os.path.join(d, f"{seed}{H.GZ}")
    H.write_history(path, h)
    H.write_env(path, {**env, "params": load_params()})
    with open(H.verdict_path(path), "w", encoding="utf-8") as f:
        json.dump({"harness_error": None, "violations": list(violations)}, f)


def test_only_clean_f_histories_are_bases_and_every_mutator_is_scored(root):
    _trial(root, 1)
    _trial(root, 2, [{"clause": "I1a"}])  # flagged: never a base
    _trial(root, 3)
    r = MR.run(root, per_arm=5, draws=1)
    assert [b["seed"] for b in r["bases"]] == [1, 3]
    k_app = sum(x["applied"] for x in r["killing"].values())
    assert k_app > 0 and sum(x["caught"] for x in r["killing"].values()) == k_app  # the model histories kill all
    assert sum(x["flagged"] for x in r["equivalent"].values()) == 0
    assert not r["raised"] and not r["misses"]
    md = MR.markdown(r)
    assert f"**{k_app}/{k_app}**" in md


def test_a_clean_verdict_without_its_history_is_refused(root):
    _trial(root, 1)
    os.remove(os.path.join(root, "results", "raw", "2051", "F", "0.1.22", f"1{H.GZ}"))
    with pytest.raises(SystemExit, match="no history"):
        MR.run(root, per_arm=5, draws=1)
