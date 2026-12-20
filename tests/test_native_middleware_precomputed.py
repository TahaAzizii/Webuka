from webuka._native import NativeMiddlewareTable


def test_native_middleware_table_precomputes_independent_phase_orders():
    table = NativeMiddlewareTable([
        {"phase": "before", "priority": 2, "sequence": 1},
        {"phase": "after", "priority": 1, "sequence": 2},
        {"phase": "before", "priority": 0, "sequence": 3},
        {"phase": "error", "priority": 0, "sequence": 4},
        {"phase": "after", "priority": 0, "sequence": 5},
    ])

    assert table.ordered_indices("before") == [2, 0]
    assert table.ordered_indices("after") == [4, 1]
    assert table.ordered_indices("error") == [3]
    # Repeated reads return the same precomputed order.
    assert table.ordered_indices("before") == [2, 0]
    assert len(table) == 5
