"""The agent classes build without LiveKit and offer exactly their route's tools."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agents  # noqa: E402
from tools import CallTools, Gateway  # noqa: E402

COMMON = {"next_case", "decide", "record_status", "end_call"}


def _names(agent) -> set[str]:
    return {getattr(t, "id", None) or getattr(t, "name", None) or t.__name__ for t in agent.tools}


@pytest.mark.parametrize("route, cls, extra", [
    ("expert", agents.CallAgent, set()),
    ("submitter", agents.SubmitterAgent, {"check_value"}),
])
def test_each_route_builds_with_its_tools(route, cls, extra):
    call = CallTools(Gateway(8770, "k"), "room", route, ["aa"])
    agent = cls(agents.instructions_for(route), call)
    assert agent.call is call
    assert _names(agent) == COMMON | extra


def test_routes_name_the_agents_and_voices():
    assert agents.ROUTES == {"expert": ("apprentice-expert", "sophie"),
                             "submitter": ("apprentice-submitter", "derek")}
