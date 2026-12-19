import pytest

import webuka


def test_package_exports_native_version():
    assert webuka.__version__
    assert webuka.version() == webuka.__version__


def test_robot_rejects_empty_token():
    with pytest.raises(ValueError):
        webuka.Robot("")


def test_bot_alias_points_to_robot():
    assert webuka.Bot is webuka.Robot
