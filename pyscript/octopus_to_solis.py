import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/London")

log = logging.getLogger("pyscript.octopus_solis-integration")

class DispatchProcessor:
    def __init__(self):
        self.dispatch_blocks=[]
    
    def consume(self, dispatches: list):
        for dispatch in dispatches:
            if dispatch and "planned_dispatches" in dispatch:
                log.error("looking at planned dispatches length %s", len(dispatch["planned_dispatches"]))
                for planned in dispatch["planned_dispatches"]:
                    self.dispatch_blocks.append(
                        {
                            "start": _parse_dt(planned["start"]),
                            "end": _parse_dt(planned["end"]),
                            "charge_in_kwh": planned.get("charge_in_kwh", 0.0),
                        }
                    )
                log.info("dispatch blocks %s", self.dispatch_blocks)
            else:
                log.error("nothing in that one")
            
    def convert_to_solis(
        self,
        reference_dt: datetime | None = None,
        core_start: time = time(0, 1),
        core_end: time = time(5, 30),
        max_slots: int = 3,
    ) -> list[dict]:
        """Merge planned dispatches with the core 00:01-05:30 charge window."""
        now_local = (reference_dt or datetime.now(LOCAL_TZ)).astimezone(LOCAL_TZ)

        # If it is already past 05:30 today, the next core window is tomorrow (00:01-05:30)
        target_date = now_local.date()
        if now_local.time() >= core_end:
            target_date += timedelta(days=1)

        # Build the guaranteed core charge window (00:01 -> 05:30 local time)
        core_block = {
            "start": datetime.combine(target_date, core_start, tzinfo=LOCAL_TZ),
            "end": datetime.combine(target_date, core_end, tzinfo=LOCAL_TZ),
            "charge_in_kwh": 0.0,
        }

        # Filter to dispatches relevant to the current/upcoming day & combine with core window
        all_blocks = [core_block]
        for block in self.dispatch_blocks:
            local_start = block["start"].astimezone(LOCAL_TZ)
            local_end = block["end"].astimezone(LOCAL_TZ)
            if local_end > core_block["start"]:
                all_blocks.append(
                    {
                        "start": local_start,
                        "end": local_end,
                        "charge_in_kwh": block["charge_in_kwh"],
                    }
                )

        # 1. Sort chronologically by Unix timestamp
        sorted_blocks = sorted(all_blocks, key=lambda b: b["start"].timestamp())

        # 2. Merge overlapping or contiguous windows
        merged: list[dict] = [sorted_blocks[0].copy()]
        for block in sorted_blocks[1:]:
            prev = merged[-1]
            if block["start"].timestamp() <= prev["end"].timestamp():
                if block["end"].timestamp() > prev["end"].timestamp():
                    prev["end"] = block["end"]
                prev["charge_in_kwh"] += block["charge_in_kwh"]
            else:
                merged.append(block.copy())

        # 3. Format into HH:MM strings for Solis charge registers
        solis_windows = []
        for slot in merged[:max_slots]:
            solis_windows.append(
                {
                    "start": slot["start"].astimezone(LOCAL_TZ).strftime("%H:%M"),
                    "end": slot["end"].astimezone(LOCAL_TZ).strftime("%H:%M"),
                }
            )

        return solis_windows
    
def discover_dispatch_sensors() -> list[str]:
    """Find all Octopus Intelligent Dispatching binary sensors automatically."""
    return [
        entity_id
        for entity_id in state.names(domain="binary_sensor")
        if entity_id.startswith("binary_sensor.octopus_energy_")
        and entity_id.endswith("_intelligent_dispatching")
    ]

def _parse_dt(value: str | datetime) -> datetime:
    """Convert ISO string or existing datetime object into LOCAL_TZ."""
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return dt.astimezone(LOCAL_TZ)

@service
async def octopus_to_solis(
    dispatch_sensors: list[str] | None = None,
    reference_dt: datetime | None = None,
    ):
    if dispatch_sensors is None:
        dispatch_sensors = discover_dispatch_sensors()
    dispatch_entity_states = []
    for sensor in dispatch_sensors:
        entity = hass.states.get(str(sensor))
        if entity:
          log.error("car sensor %s state %s",entity,entity.state)
          dispatch_entity_states.append(entity.attributes)
      
    dispatchProcessor = DispatchProcessor()
    dispatchProcessor.consume(dispatch_entity_states)
    solis_windows = dispatchProcessor.convert_to_solis(reference_dt=reference_dt)
    if solis_windows:
        await service.call("pyscript", "apply_solis_windows", windows=solis_windows)

    return solis_windows