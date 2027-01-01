"""I3d: the probe's disk_format records (docs/history-schema.md) against a disk the log was written on."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_checker_unit import H, fails, run  # noqa: E402
from checker import i3_disk as c3  # noqa: E402


def fmt(h, rt, result, m="m1", L="L", disk_id="d1"):
    kw = {} if result == "header_lost" else {"disk_id": disk_id, "version": 1, "created_lineage": "L",
                                              "created_boot": "b", "zeroed_to": 1025}
    return h.pr("disk_format", rt, m=m, L=L, result=result, **kw)


def forked(h):
    h.op("create", "m1", 0.9, 0.95, args={"lineage": "L"})
    h.op("fork", "m2", 1.5, 1.6, args={"lineage": "L2", "parent": "m1"}, point="p1")
    return {"lineage_parent": {"L2": "L"}}


def test_i3d_passes_honest_format_restart_and_fork():
    h = H(); env = forked(h)
    fmt(h, 1.0, "fresh")
    fmt(h, 1.3, "existing")  # a cold restart of m1 finds its header
    fmt(h, 1.7, "existing", m="m2", L="L2")  # the fork's copy of the disk
    assert run(c3.i3d, h, env) == []


def test_i3d_header_lost():
    h = H(); fmt(h, 1.0, "fresh"); fmt(h, 2.0, "header_lost")
    fails(c3.i3d, "I3d", h)


def test_i3d_reformat_on_restart():
    h = H(); fmt(h, 1.0, "fresh"); fmt(h, 2.0, "fresh", disk_id="d2")
    fails(c3.i3d, "I3d", h)


def test_i3d_fork_on_blank_or_foreign_disk():
    h = H(); env = forked(h); fmt(h, 1.0, "fresh"); fmt(h, 1.7, "fresh", m="m2", L="L2", disk_id="d9")
    fails(c3.i3d, "I3d", h, env)
    h = H(); env = forked(h); fmt(h, 1.0, "fresh"); fmt(h, 1.7, "existing", m="m2", L="L2", disk_id="d9")
    fails(c3.i3d, "I3d", h, env)
