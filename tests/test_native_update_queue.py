import pytest

from webuka._native import NativeUpdateQueue


def test_queue_preserves_fifo_order_and_capacity():
    queue = NativeUpdateQueue(2)
    assert queue.remaining_capacity == 2
    assert queue.try_push({"update_id": 1})
    assert queue.try_push({"update_id": 2})
    assert not queue.try_push({"update_id": 3})
    assert len(queue) == 2
    assert queue.remaining_capacity == 0
    assert queue.try_pop() == {"update_id": 1}
    assert queue.try_pop() == {"update_id": 2}
    assert queue.try_pop() is None


def test_queue_close_rejects_new_updates_but_drains_existing():
    queue = NativeUpdateQueue(2)
    assert queue.try_push({"update_id": "pending"})
    queue.close()
    assert queue.is_closed
    assert not queue.try_push({"update_id": "late"})
    assert queue.try_pop() == {"update_id": "pending"}
    assert queue.try_pop() is None


@pytest.mark.parametrize("capacity", [0, -1, 1_000_001])
def test_queue_rejects_invalid_capacity(capacity):
    with pytest.raises(ValueError, match="capacity"):
        NativeUpdateQueue(capacity)


def test_queue_rejects_non_json_payload():
    queue = NativeUpdateQueue()
    with pytest.raises(ValueError, match="JSON-compatible"):
        queue.try_push({"bad": object()})


def test_queue_batch_drain_is_fifo_and_respects_limit():
    queue = NativeUpdateQueue(4)
    for update_id in range(4):
        assert queue.try_push({"update_id": update_id})

    assert queue.drain(2) == [{"update_id": 0}, {"update_id": 1}]
    assert len(queue) == 2
    assert queue.drain() == [{"update_id": 2}, {"update_id": 3}]
    assert queue.drain() == []


def test_queue_batch_enqueue_is_atomic_when_capacity_is_insufficient():
    queue = NativeUpdateQueue(2)
    assert queue.try_push({"update_id": "existing"})
    assert not queue.try_push_many([
        {"update_id": "batch-1"},
        {"update_id": "batch-2"},
    ])
    assert queue.drain() == [{"update_id": "existing"}]


def test_queue_batch_enqueue_preserves_order_and_validates_all_items():
    queue = NativeUpdateQueue(3)
    assert queue.try_push_many([
        {"update_id": 1},
        {"update_id": 2},
    ])
    assert queue.drain() == [{"update_id": 1}, {"update_id": 2}]

    with pytest.raises(ValueError, match="JSON-compatible"):
        queue.try_push_many([{"update_id": 3}, {"bad": object()}])
    assert len(queue) == 0


def test_queue_batch_enqueue_rejects_non_object_updates():
    queue = NativeUpdateQueue(2)
    with pytest.raises(ValueError, match="JSON object"):
        queue.try_push_many([{"update_id": 1}, ["not", "an", "object"]])
    assert len(queue) == 0


def test_queue_grouped_drain_preserves_first_seen_group_and_chat_fifo():
    queue = NativeUpdateQueue(5)
    assert queue.try_push_many([
        {"chat_id": "chat-a", "message_id": "a1"},
        {"chat_id": "chat-b", "message_id": "b1"},
        {"new_message": {"chat_id": "chat-a"}, "message_id": "a2"},
        {"type": "non-chat-event"},
    ])
    assert queue.drain_grouped() == [
        [
            {"chat_id": "chat-a", "message_id": "a1"},
            {"new_message": {"chat_id": "chat-a"}, "message_id": "a2"},
        ],
        [{"chat_id": "chat-b", "message_id": "b1"}],
        [{"type": "non-chat-event"}],
    ]
    assert len(queue) == 0
