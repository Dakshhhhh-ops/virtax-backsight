from report import blocks


def test_committed_blocks_table_is_current():
    with open(blocks.OUT, encoding="utf-8") as f:
        assert f.read() == blocks.build(), "run python -m report.blocks"


def test_blocks_are_ten_seed_lines():
    assert blocks.by_block([(0, True, 0), (9, False, 0), (10, True, 0), (23, True, 0)]) == [[True, False], [True], [True]]
