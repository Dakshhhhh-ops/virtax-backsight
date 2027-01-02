from report import sequential


def test_committed_sequential_table_is_current():
    with open(sequential.OUT, encoding="utf-8") as f:
        assert f.read() == sequential.build(), "run python -m report.sequential"
