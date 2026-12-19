import webuka


def test_public_client_names_are_webot_and_bot_only():
    assert hasattr(webuka, "Webot")
    assert hasattr(webuka, "Bot")
    assert not hasattr(webuka, "Robot")
    assert "Robot" not in webuka.__all__
