"""Run the warehouse work phases on a deterministic, bounded tick clock."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from ..domain.grid import Location, Position, Warehouse
from ..domain.orders import OrderQueue, OrderRecord, OrderStatus
from ..domain.robots import RobotState
from .deadlock import Cycle
from .metrics import RunMetrics, RunSummary
from .work import OrderWork, WorkStep

if TYPE_CHECKING:
    from ..scenario import RobotType, Scenario


class StopReason(Enum):
    ALL_ORDERS_COMPLETE = "all_orders_complete"
    TICK_LIMIT = "tick_limit"


@dataclass(frozen=True, slots=True)
class RobotSnapshot:
    id: str
    type: RobotType
    position: Position
    state: RobotState
    battery: int
    capacity: int


@dataclass(frozen=True, slots=True)
class SimulationSnapshot:
    tick: int
    stop_reason: StopReason | None
    robots: tuple[RobotSnapshot, ...]
    orders: tuple[OrderRecord, ...]
    pending_order_ids: tuple[str, ...]
    dock_claims: tuple[tuple[Location, str], ...]
    unresolved_deadlocks: tuple[Cycle, ...]
    deadlocks_resolved: int
    last_step: WorkStep | None


class Simulation:
    """Own one run from a validated scenario and explicit integer seed.

    Each tick delegates to OrderWork for repairs and faults, charging and
    dispatch, movement and energy debit, order service, and deadlock
    observation, in that order. Termination is evaluated after the tick.
    """

    def __init__(self, scenario: Scenario, *, seed: int) -> None:
        if type(seed) is not int:
            raise ValueError("simulation seed must be an integer")
        if type(scenario.max_ticks) is not int or scenario.max_ticks <= 0:
            raise ValueError("simulation max_ticks must be a positive integer")
        warehouse = scenario.to_warehouse()
        self._robots = tuple(sorted(scenario.to_fleet(), key=lambda robot: robot.id))
        self._robot_types = {spec.id: spec.type for spec in scenario.robots}
        self._queue = OrderQueue(warehouse, scenario.to_orders())
        self._work = OrderWork(self._queue, self._robots, faults=scenario.faults, seed=seed)
        self._metrics = RunMetrics()
        self._max_ticks = scenario.max_ticks
        self._tick = 0
        self._last_step: WorkStep | None = None
        self._stop_reason = self._evaluate_stop()

    @property
    def warehouse(self) -> Warehouse:
        return self._queue.warehouse

    @property
    def tick(self) -> int:
        return self._tick

    @property
    def stop_reason(self) -> StopReason | None:
        return self._stop_reason

    def snapshot(self) -> SimulationSnapshot:
        """Read immutable state in robot-ID, scenario-order, and dock-coordinate order."""
        robots = tuple(
            RobotSnapshot(robot.id, self._robot_types[robot.id], robot.position,
                          robot.state, robot.battery, robot.capacity)
            for robot in self._robots
        )
        claims = tuple(sorted(self._work.dock_claims.items(), key=lambda item: (
            item[0].row, item[0].column,
        )))
        return SimulationSnapshot(
            self._tick, self._stop_reason, robots, self._queue.records_snapshot(),
            tuple(record.order.id for record in self._queue.pending_snapshot()),
            claims, self._work.unresolved_deadlocks, self._work.deadlocks_resolved, self._last_step,
        )

    def _evaluate_stop(self) -> StopReason | None:
        if all(record.status is OrderStatus.COMPLETED for record in self._queue.records_snapshot()):
            return StopReason.ALL_ORDERS_COMPLETE
        if self._tick >= self._max_ticks:
            return StopReason.TICK_LIMIT
        return None

    def _advance(self) -> None:
        next_tick = self._tick + 1
        self._last_step = self._work.step(next_tick)
        self._metrics.record_tick(self._last_step.events)
        self._tick = next_tick
        self._stop_reason = self._evaluate_stop()

    def step(self) -> SimulationSnapshot:
        """Advance one tick, or return the terminal snapshot if already stopped."""
        if self._stop_reason is None:
            self._advance()
        return self.snapshot()

    def run(self) -> SimulationSnapshot:
        """Continue the current run until it reaches a terminal state."""
        while self._stop_reason is None:
            self._advance()
        return self.snapshot()

    def summary(self) -> RunSummary:
        """Return the final metrics once the simulation has stopped."""
        if self._stop_reason is None:
            raise RuntimeError("simulation summary requires a finished run")
        return self._metrics.summary(
            self._queue.records_snapshot(), self._robot_types, self._work.deadlocks_resolved
        )
