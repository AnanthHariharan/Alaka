import os

import pytest

pytestmark = pytest.mark.live
live = pytest.mark.skipif(os.environ.get("ALAKA_LIVE") != "1", reason="set ALAKA_LIVE=1 for live smoke tests")


@live
def test_plaid_sandbox_live():
    from alaka.preflight import check_sandbox
    assert "OK" in check_sandbox()


@live
def test_jev_live():
    from alaka.preflight import check_jev
    assert check_jev()["model_reported"]
