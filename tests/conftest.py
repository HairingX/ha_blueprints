"""Shared fixtures."""

import asyncio
import logging

from homeassistant.helpers.script import _StopScript
import pytest

from room import Room, fetch_blackshome


def pytest_sessionstart(session):
    fetch_blackshome()


def ignore_interrupted_stop() -> None:
    """Home Assistant logs an error when a `stop` action is reached in the same
    moment as the automation restarts. The automation was ending anyway, and the
    original blueprint does it too. Every other error still fails the test."""
    loop = asyncio.get_running_loop()
    handler = loop.get_exception_handler()

    def handle(loop, context):
        if not isinstance(context.get("exception"), _StopScript):
            handler(loop, context)

    loop.set_exception_handler(handle)


@pytest.fixture
def make_room(hass, freezer, tmp_path):
    async def _make(blueprint, inputs, *more, **kwargs):
        ignore_interrupted_stop()
        room = Room(hass, freezer, **kwargs)
        await room.setup([(blueprint, inputs), *more], tmp_path)
        return room

    return _make


@pytest.fixture
def expected_lingering_timers() -> bool:
    """An automation that is still waiting when a test ends is not an error."""
    return True


@pytest.fixture(autouse=True)
def no_automation_errors(caplog):
    """Fail when the automation logs an error: its result cannot be trusted."""
    yield
    errors = [
        r.getMessage()
        for r in caplog.get_records("call")
        if r.levelno >= logging.ERROR and r.name.startswith("homeassistant")
    ]
    assert not errors, errors
