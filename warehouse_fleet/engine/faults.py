"""Seeded tick-start fault checks and stationary repair."""

from collections.abc import Iterable
from dataclasses import dataclass
from random import Random

from ..domain.orders import OrderQueue
from ..domain.robots import Robot, RobotState
from .charging import ChargingManager
from .events import EventLog, coordinates


@dataclass(frozen=True, slots=True)
class FaultSettings:
    probability: float
    repair_duration: int

    def __post_init__(self) -> None:
        if type(self.probability) not in (int, float) or not 0 <= self.probability <= 1:
            raise ValueError("probability must be a number between zero and one")
        if type(self.repair_duration) is not int or self.repair_duration <= 0:
            raise ValueError("repair_duration must be a positive integer")


@dataclass(frozen=True, slots=True)
class FaultEvent:
    robot_id: str
    repair_tick: int


@dataclass(frozen=True, slots=True)
class FaultPhase:
    faults: tuple[FaultEvent, ...] = ()
    repaired: tuple[str, ...] = ()


class FaultManager:
    """Own one seeded random stream and the repair deadlines for a run."""

    def __init__(self, settings: FaultSettings, *, seed: int) -> None:
        if type(seed) is not int:
            raise ValueError("fault seed must be an integer")
        self._settings = settings
        self._rng = Random(seed)
        self._repair_due: dict[str, int] = {}
        self._last_tick = -1

    def apply(
        self, tick: int, robots: Iterable[Robot], queue: OrderQueue, charging: ChargingManager,
        *, events: EventLog | None = None,
    ) -> FaultPhase:
        """Repair due robots, then draw once for each operational robot by ID."""
        if type(tick) is not int or tick <= self._last_tick or tick < queue.latest_tick:
            raise ValueError("fault phase requires a new tick at or after the latest queue update")
        fleet = sorted(robots, key=lambda robot: robot.id)
        if len({robot.id for robot in fleet}) != len(fleet):
            raise ValueError("fault phase fleet contains duplicate robot IDs")

        repaired = []
        for robot in fleet:
            repair_tick = self._repair_due.get(robot.id)
            if repair_tick is not None and repair_tick <= tick:
                robot.transition(RobotState.NEEDS_DOCK if robot.is_low else RobotState.IDLE)
                del self._repair_due[robot.id]
                repaired.append(robot.id)
                if events is not None:
                    events.emit(1, "repair", robot_id=robot.id, location=coordinates(robot.location),
                                battery=robot.battery, state=robot.state.value)

        faults = []
        for robot in fleet:
            if robot.state is RobotState.FAULTED or self._rng.random() >= self._settings.probability:
                continue
            record = queue.active_for(robot.id)
            if record is not None and record.assignment is not None:
                if queue.release(record.assignment, robot, tick=tick) and events is not None:
                    events.record_release(1, queue.record(record.order.id), "fault")
            charging.release_claim(robot.id)
            robot.transition(RobotState.FAULTED)
            repair_tick = tick + self._settings.repair_duration
            self._repair_due[robot.id] = repair_tick
            faults.append(FaultEvent(robot.id, repair_tick))
            if events is not None:
                events.emit(1, "fault", robot_id=robot.id, location=coordinates(robot.location),
                            battery=robot.battery, repair_tick=repair_tick)
        self._last_tick = tick
        return FaultPhase(tuple(faults), tuple(repaired))
