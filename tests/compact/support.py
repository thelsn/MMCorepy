from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable, List, Tuple

from mmcore_compact import CMMCore, Device, DeviceAdapter, installDemoAdapter


def build_core(*, load_processor: bool = False, load_stage: bool = False, initialize: bool = True, ready_roles: bool = False) -> CMMCore:
    core = installDemoAdapter(CMMCore())
    core.loadDevice("cam", "DemoAdapter", "MockCamera")
    core.loadDevice("sh", "DemoAdapter", "MockShutter")
    if load_processor:
        core.loadDevice("proc", "DemoAdapter", "InvertProcessor")
    if load_stage:
        core.loadDevice("stage", "DemoAdapter", "MockStage")
    if initialize:
        core.initializeAllDevices()
    if ready_roles:
        core.setCameraDevice("cam")
        core.setShutterDevice("sh")
        if load_processor:
            core.setImageProcessorDevice("proc")
        if load_stage:
            core.setProperty("Core", "Focus", "stage")
    return core


def build_ready_core(*, load_processor: bool = False, load_stage: bool = False) -> CMMCore:
    return build_core(load_processor=load_processor, load_stage=load_stage, initialize=True, ready_roles=True)


def wait_for(predicate: Callable[[], bool], timeout: float = 1.0, step: float = 0.01, message: str = "condition timed out") -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(step)
    if predicate():
        return
    raise AssertionError(message)


@dataclass
class RecordedEvent:
    name: str
    payload: dict


class RecordingCallback:
    def __init__(self):
        self.events: List[RecordedEvent] = []

    def __call__(self, event: str, payload: dict) -> None:
        self.events.append(RecordedEvent(event, dict(payload)))

    def names(self) -> List[str]:
        return [event.name for event in self.events]

    def payloads(self, event_name: str) -> List[dict]:
        return [event.payload for event in self.events if event.name == event_name]

    def count(self, event_name: str) -> int:
        return len(self.payloads(event_name))


class BusyDevice(Device):
    deviceType = "Generic"

    def __init__(self, busy_for: float = 0.05):
        super().__init__("BusyDevice")
        self.properties["Mode"] = "busy"
        self._busy_until = time.time() + busy_for

    def busy(self) -> bool:
        return time.time() < self._busy_until


def build_busy_core(busy_for: float = 0.05) -> Tuple[CMMCore, str]:
    core = CMMCore()
    core.registerAdapter(DeviceAdapter("BusyAdapter", {"BusyDevice": lambda: BusyDevice(busy_for)}))
    core.loadDevice("busy", "BusyAdapter", "BusyDevice")
    core.initializeAllDevices()
    return core, "busy"
