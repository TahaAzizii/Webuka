import webuka


def test_public_client_names_are_webot_and_bot_only():
    assert hasattr(webuka, "Webot")
    assert hasattr(webuka, "Bot")
    assert not hasattr(webuka, "Robot")
    assert "Robot" not in webuka.__all__

def test_public_type_stub_does_not_advertise_robot_alias():
    from pathlib import Path

    stub = Path(__file__).resolve().parents[1] / "python" / "webuka" / "__init__.pyi"
    source = stub.read_text(encoding="utf-8")
    assert "Robot = Webot" not in source

