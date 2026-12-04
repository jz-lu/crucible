"""Browser journeys must not depend on which wall-clock second starts CI."""
from pathlib import Path
import runpy

import pytest

from crucible.app import current_round


server = runpy.run_path(str(Path(__file__).parent / "browser/server.py"))


@pytest.mark.parametrize("offset", [0, 1, 1800, 3599.999])
def test_fixture_round_is_stable_across_wall_clock_boundary_but_still_expires(offset):
    elapsed = [100.0]
    clock = server["stable_round_clock"](wall_time=3_600_000 + offset, monotonic=lambda: elapsed[0])
    round_ = current_round(clock())
    assert round_["ends_at"] - clock() == 3540
    # A reload/round read during the longest allowed shard retains its round;
    # time is not frozen and the actual round boundary still works.
    elapsed[0] += 20 * 60
    assert current_round(clock()) == round_
    assert round_["ends_at"] - clock() == 2340
    elapsed[0] += 2340
    assert current_round(clock())["id"] == round_["id"] + 1


def test_manual_preview_cannot_enable_the_automated_clock():
    with pytest.raises(ValueError, match="real clock"):
        server["main"](presentation_preview=True, stable_round=True)
