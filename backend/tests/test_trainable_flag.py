from db.ops_partitions import SPECS


def test_items_carry_the_is_trainable_column():
    assert "is_trainable" in SPECS["items"].columns
