from tests._orm import Item


def test_item_has_is_trainable_column():
    assert "is_trainable" in Item.__table__.columns
    assert Item.__table__.columns["is_trainable"].default.arg == 0
