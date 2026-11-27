import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import pytest
import asyncio

from pyscript.octopus_to_solis import DispatchProcessor, octopus_to_solis

LOCAL_TZ = ZoneInfo("Europe/London")
REF_DATE = datetime(2026, 11, 27, 0, 0, tzinfo=LOCAL_TZ)
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "car_dispatch.json"


@pytest.fixture
def mock_dispatch_attrs():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_no_dispatches_returns_core_window_only():
    """When Octopus has no planned dispatches, keep the 00:01-05:30 core window."""
    processor = DispatchProcessor()
    processor.consume([{"planned_dispatches": []}])

    windows = processor.convert_to_solis(reference_dt=REF_DATE)

    assert windows == [
        {"start": "00:01", "end": "05:30"}
    ]


def test_fixture_absorbs_inside_slot_and_keeps_morning_slot(mock_dispatch_attrs):
    """03:30-05:30 is absorbed into 00:01-05:30; 07:30-08:00 stays as Slot 2."""
    processor = DispatchProcessor()
    processor.consume([mock_dispatch_attrs])

    windows = processor.convert_to_solis(reference_dt=REF_DATE)

    assert windows == [
        {"start": "00:01", "end": "05:30"},
        {"start": "07:30", "end": "08:00"},
    ]


def test_dispatch_extending_past_0600_merges_with_core():
    """A 05:30-07:00 dispatch should extend the core window to 00:01-07:00."""
    processor = DispatchProcessor()
    processor.consume([
        {
            "planned_dispatches": [
                {
                    "start": "2026-11-27T05:30:00+00:00",
                    "end": "2026-11-27T07:00:00+00:00",
                    "charge_in_kwh": -10.5,
                }
            ]
        }
    ])

    windows = processor.convert_to_solis(reference_dt=REF_DATE)

    assert windows == [
        {"start": "00:01", "end": "07:00"}
    ]


def test_unsorted_and_multiple_slots_capped_at_max_3():
    """Out-of-order dispatches are sorted, merged, and capped at 3 Solis slots."""
    processor = DispatchProcessor()
    processor.consume([
        {
            "planned_dispatches": [
                # Slot 4 (should be dropped by max_slots=3)
                {"start": "2026-11-27T21:00:00+00:00", "end": "2026-11-27T22:00:00+00:00", "charge_in_kwh": -7.0},
                # Slot 3
                {"start": "2026-11-27T14:00:00+00:00", "end": "2026-11-27T15:00:00+00:00", "charge_in_kwh": -6.0},
                # Slot 2 (two adjacent blocks that merge into 09:00-10:00)
                {"start": "2026-11-27T09:30:00+00:00", "end": "2026-11-27T10:00:00+00:00", "charge_in_kwh": -2.5},
                {"start": "2026-11-27T09:00:00+00:00", "end": "2026-11-27T09:30:00+00:00", "charge_in_kwh": -2.5},
            ]
        }
    ])

    windows = processor.convert_to_solis(reference_dt=REF_DATE, max_slots=3)

    assert windows == [
        {"start": "00:01", "end": "05:30"},
        {"start": "09:00", "end": "10:00"},
        {"start": "14:00", "end": "15:00"},
    ]


def test_end_to_end_octopus_to_solis_service_call(pyscript_mocks, mock_dispatch_attrs):
    """Full flow: reads 3 sensors, ignores missing/off ones, and calls apply_solis_windows."""
    fake_entities = {
        "binary_sensor.car_1": None,
        "binary_sensor.car_2": SimpleNamespace(state="off", attributes={}),
        "binary_sensor.car_3": SimpleNamespace(state="on", attributes=mock_dispatch_attrs),
    }
    pyscript_mocks["hass"].states.get.side_effect = lambda eid: fake_entities.get(eid)

    # Pass reference_dt through if you expose it as an optional parameter on octopus_to_solis
    windows = asyncio.run( 
        octopus_to_solis(
            ["binary_sensor.car_1", "binary_sensor.car_2", "binary_sensor.car_3"],
            reference_dt=REF_DATE,
        )
    )

    assert len(windows) == 2
    pyscript_mocks["service"].call.assert_awaited_once_with(
        "pyscript",
        "apply_solis_windows",
        windows=windows,
    )

def test_octopus_to_solis_auto_discovers_and_merges_multiple_cars(pyscript_mocks, mock_dispatch_attrs):
    """Calling octopus_to_solis() with no args auto-discovers all matching sensors."""
    car_1 = "binary_sensor.octopus_energy_00000000_0000_0000_0000_0000000000_intelligent_dispatching"
    car_2 = "binary_sensor.octopus_energy_11111111_2222_3333_4444_5555555555_intelligent_dispatching"

    pyscript_mocks["state"].names.return_value = [
        car_1,
        car_2,
        "binary_sensor.octopus_energy_saving_session",  # Ignored
        "binary_sensor.front_door",                     # Ignored
    ]

    # Car 1 uses your fixture (03:30-05:30 + 07:30-08:00)
    # Car 2 adds an overlapping/adjacent morning slot (08:00-09:00) that merges into 07:30-09:00
    car_2_attrs = {
        "planned_dispatches": [
            {
                "start": "2026-11-27T08:00:00+00:00",
                "end": "2026-11-27T09:00:00+00:00",
                "charge_in_kwh": -7.0,
            }
        ]
    }

    fake_entities = {
        car_1: SimpleNamespace(state="on", attributes=mock_dispatch_attrs),
        car_2: SimpleNamespace(state="on", attributes=car_2_attrs),
    }
    pyscript_mocks["hass"].states.get.side_effect = lambda eid: fake_entities.get(eid)
    pyscript_mocks["state"].getattr.side_effect = (
        lambda eid: fake_entities[eid].attributes if eid in fake_entities else None
    )

    windows = asyncio.run(
        octopus_to_solis(reference_dt=REF_DATE)
    )  # No sensor list passed -> triggers auto-discovery

    pyscript_mocks["state"].names.assert_called_once_with(domain="binary_sensor")
    assert pyscript_mocks["hass"].states.get.call_count == 2
    assert windows == [
        {"start": "00:01", "end": "05:30"},
        {"start": "07:30", "end": "09:00"},
    ]
    pyscript_mocks["service"].call.assert_awaited_once_with(
        "pyscript",
        "apply_solis_windows",
        windows=windows,
    )

def test_consume_handles_live_ha_datetime_objects():
    """Live HA Octopus attributes contain datetime objects rather than ISO strings."""
    processor = DispatchProcessor()
    processor.consume([
        {
            "planned_dispatches": [
                {
                    "start": datetime(2026, 11, 27, 7, 30, tzinfo=timezone.utc),
                    "end": datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc),
                    "charge_in_kwh": -1.216,
                }
            ]
        }
    ])

    windows = processor.convert_to_solis(reference_dt=REF_DATE)

    assert windows == [
        {"start": "00:01", "end": "05:30"},
        {"start": "07:30", "end": "08:00"},
    ]