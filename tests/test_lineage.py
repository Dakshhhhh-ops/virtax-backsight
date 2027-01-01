from store.history import fix_lineage


def test_fork_probe_gets_driver_lineage_not_inherited_env():
    h = [
        {"src": "driver", "id": "d1", "op": "create", "machine": "m1", "args": {"lineage": "L0"}},
        {"src": "driver", "id": "d2", "op": "start_from_point", "machine": "m2", "args": {"lineage": "L1"}},
        {"src": "probe", "id": "p1", "machine": "m2", "lineage": "L0", "kind": "heartbeat", "seq": 1},
        {"src": "probe", "id": "p2", "machine": "m9", "lineage": "L0", "kind": "heartbeat", "seq": 1},
    ]
    out = fix_lineage(h)
    assert out[2]["lineage"] == "L1"
    assert out[3]["lineage"] == "L0" and out[3]["lineage_unverified"] is True
    assert h[2]["lineage"] == "L0"  # input untouched


def test_joint_row_is_one_folder():
    import os
    from store.history import trial_dir
    assert trial_dir("raw", "#2017/#2057", "P", "v0.1.20") == os.path.join("raw", "2017+2057", "P", "0.1.20")
