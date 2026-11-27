import builtins
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest


def _decorator(*args, **kwargs):
    return args[0] if len(args) == 1 and callable(args[0]) and not kwargs else (lambda f: f)


def _make_mocks():
    svc = MagicMock(side_effect=_decorator)
    svc.call = AsyncMock()
    hass = MagicMock()
    hass.states.get = MagicMock(return_value=None)
    return {
        "hass": hass,
        "state": MagicMock(get=MagicMock(return_value=None), getattr=MagicMock(return_value={})),
        "service": svc,
        "log": MagicMock(),
        "task": MagicMock(sleep=AsyncMock()),
        "state_trigger": _decorator,
        "time_trigger": _decorator,
        "event_trigger": _decorator,
    }


def pytest_configure(config):
    for k, v in _make_mocks().items():
        setattr(builtins, k, v)


@pytest.fixture(autouse=True)
def pyscript_mocks():
    mocks = _make_mocks()
    for k, v in mocks.items():
        setattr(builtins, k, v)
    yield mocks
