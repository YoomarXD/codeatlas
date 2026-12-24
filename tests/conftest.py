"""No test looks at the real computer, except the one that is about that."""

import time
from types import SimpleNamespace

import pytest

from codeatlas import layers


def computer(**parts):
    """What Machine.look() returns, for a made-up computer."""
    return SimpleNamespace(
        **{
            "processes": {},
            "listeners": [],
            "links": set(),
            "sockets": {},
            "units": {},
            "jobs": [],
            "containers": {},
            "booted": time.time() - 86400,
            "ephemeral": 32768,
        }
        | parts
    )


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    """Set machine.now to change what is running. The adapter then sees it on its next look."""
    held = SimpleNamespace(now=computer())
    services = layers.installed().get("services")
    if services:
        monkeypatch.setattr(services, "machine", SimpleNamespace(look=lambda: held.now))
        services.home = None
    return held
