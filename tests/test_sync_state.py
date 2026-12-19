from webuka import Bot


def test_sync_state_proxy_uses_blocking_methods():
    bot = Bot("test-token")
    bot.state.set("step", {"value": 2}, namespace="flow")
    assert bot.state.get("step", namespace="flow") == {"value": 2}
    assert bot.state.delete("step", namespace="flow")
    assert bot.state.get("step", namespace="flow") is None
