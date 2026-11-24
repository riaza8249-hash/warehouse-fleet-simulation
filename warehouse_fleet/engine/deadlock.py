"""Deterministic wait-cycle detection and temporary refuge planning."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from ..domain.grid import Location, Position, Warehouse
from ..domain.orders import Assignment, OrderStatus
from ..domain.robots import Robot, can_enter
from .movement import MoveDecision, MoveIntent
from .navigation import Route, iterative_route

Cycle = tuple[str, ...]
Objective = tuple[Assignment, OrderStatus] | Location


@dataclass(frozen=True, slots=True)
class WaitDependency:
    intent: MoveIntent
    blocker: str


def wait_dependencies(
    decisions: Iterable[MoveDecision], moves: Iterable[MoveIntent], eligible: Iterable[str]
) -> tuple[WaitDependency, ...]:
    """Keep concrete primary and alternate blockers for robots that are still waiting."""
    waiting = set(eligible).difference(move.robot_id for move in moves)
    return tuple(
        WaitDependency(decision.intent, decision.blocker_id)
        for decision in decisions
        if (not decision.approved and decision.blocker_id is not None
            and decision.intent.robot_id in waiting and decision.blocker_id != decision.intent.robot_id)
    )


def detect_cycles(dependencies: Iterable[WaitDependency]) -> tuple[Cycle, ...]:
    """Return the sorted memberships of mutually reachable wait groups."""
    outgoing: dict[str, set[str]] = {}
    incoming: dict[str, set[str]] = {}
    for dependency in dependencies:
        waiter, blocker = dependency.intent.robot_id, dependency.blocker
        outgoing.setdefault(waiter, set()).add(blocker)
        outgoing.setdefault(blocker, set())
        incoming.setdefault(blocker, set()).add(waiter)
        incoming.setdefault(waiter, set())

    # First DFS records finish order. The reverse graph then isolates components.
    visited: set[str] = set()
    finished: list[str] = []
    for start in sorted(outgoing):
        pending = [(start, False)]
        while pending:
            node, exiting = pending.pop()
            if exiting:
                finished.append(node)
            elif node not in visited:
                visited.add(node)
                pending.append((node, True))
                pending.extend((other, False) for other in sorted(outgoing[node], reverse=True))

    visited.clear()
    cycles: list[Cycle] = []
    for start in reversed(finished):
        members: list[str] = []
        stack = [start]
        while stack:
            node = stack.pop()
            if node not in visited:
                visited.add(node)
                members.append(node)
                stack.extend(sorted(incoming[node], reverse=True))
        if len(members) > 1:
            cycles.append(tuple(sorted(members)))
    return tuple(sorted(cycles))


@dataclass(frozen=True, slots=True)
class DeadlockEvent:
    kind: Literal["detected", "yield_started", "interrupted", "resolved"]
    members: Cycle
    robot_id: str | None = None
    refuge: Location | None = None


@dataclass(frozen=True, slots=True)
class YieldPlan:
    members: Cycle
    robot_id: str
    route: Route


@dataclass(frozen=True, slots=True)
class _Recovery:
    members: Cycle
    robot_id: str
    refuge: Location
    protected: frozenset[Position]
    objectives: tuple[tuple[str, Objective], ...]


class DeadlockResolver:
    def __init__(self, warehouse: Warehouse) -> None:
        self._warehouse = warehouse
        self._previous: set[Cycle] = set()
        self._last_tick: int | None = None
        self._confirmed: dict[Cycle, tuple[WaitDependency, ...]] = {}
        self._attempted: set[Cycle] = set()
        self._active: _Recovery | None = None
        self._awaiting_observation: Cycle | None = None
        self._resolved_count = 0

    @property
    def unresolved(self) -> tuple[Cycle, ...]:
        return tuple(sorted(self._confirmed))

    @property
    def resolved_count(self) -> int:
        return self._resolved_count

    @staticmethod
    def _unchanged(recovery: _Recovery, objectives: Mapping[str, Objective]) -> bool:
        return all(objectives.get(robot_id) == objective for robot_id, objective in recovery.objectives)

    @staticmethod
    def _excluded(
        robot: Robot, robots: Mapping[str, Robot], protected: frozenset[Position]
    ) -> set[Location]:
        occupied = {other.position for other in robots.values() if other.id != robot.id}
        return {pose.location for pose in occupied | protected if pose.layer is robot.layer}

    def _find_refuge(
        self, robot: Robot, excluded: set[Location], members: Cycle,
        safe: Callable[[Robot, Route, Cycle], bool],
    ) -> Route | None:
        start = robot.location
        candidates = sorted(
            (
                (abs(start.row - cell.row) + abs(start.column - cell.column), cell.row, cell.column, cell)
                for cell in self._warehouse.cells
                if cell != start and cell not in excluded
                and can_enter(self._warehouse, robot, cell, dock_goal=None)
            ),
            key=lambda candidate: candidate[:3],
        )
        best: Route | None = None
        for lower_bound, _, _, refuge in candidates:
            if best is not None and lower_bound > len(best) - 1:
                break
            route = iterative_route(self._warehouse, robot, start, refuge, excluded=excluded)
            if route is None or not safe(robot, route, members):
                continue
            if best is None or (len(route), refuge.row, refuge.column) < (
                len(best), best[-1].row, best[-1].column
            ):
                best = route
        return best

    def propose_yield(
        self, robots: Mapping[str, Robot], objectives: Mapping[str, Objective],
        safe: Callable[[Robot, Route, Cycle], bool],
    ) -> tuple[YieldPlan | None, tuple[DeadlockEvent, ...]]:
        """Resume one valid recovery or choose a refuge for a confirmed cycle."""
        events: list[DeadlockEvent] = []
        recovery = self._active
        if recovery is not None:
            robot = robots[recovery.robot_id]
            if self._unchanged(recovery, objectives):
                if robot.location == recovery.refuge and safe(robot, (robot.location,), recovery.members):
                    return YieldPlan(recovery.members, robot.id, (robot.location,)), ()
                excluded = self._excluded(robot, robots, recovery.protected)
                route = iterative_route(
                    self._warehouse, robot, robot.location, recovery.refuge, excluded=excluded
                )
                if route is not None and safe(robot, route, recovery.members):
                    return YieldPlan(recovery.members, robot.id, route), ()
            events.append(self._interrupt(recovery))

        for members, dependencies in sorted(self._confirmed.items()):
            if members == self._awaiting_observation or any(robot_id not in objectives for robot_id in members):
                continue
            priority = {dependency.intent.robot_id: dependency.intent.priority for dependency in dependencies}
            protected = frozenset(
                {robots[robot_id].position for robot_id in members}
                | {Position(item.intent.target, item.intent.layer) for item in dependencies}
            )
            for robot_id in sorted(members, key=lambda key: (-priority[key], key)):
                robot = robots[robot_id]
                excluded = self._excluded(robot, robots, protected)
                route = self._find_refuge(robot, excluded, members, safe)
                if route is None:
                    continue
                refuge = route[-1]
                self._active = _Recovery(
                    members, robot_id, refuge, protected,
                    tuple((member, objectives[member]) for member in members),
                )
                if members not in self._attempted:
                    events.append(DeadlockEvent("yield_started", members, robot_id, refuge))
                    self._attempted.add(members)
                return YieldPlan(members, robot_id, route), tuple(events)
        return None, tuple(events)

    def _interrupt(self, recovery: _Recovery) -> DeadlockEvent:
        self._active = None
        return DeadlockEvent("interrupted", recovery.members, recovery.robot_id, recovery.refuge)

    def observe_progress(
        self, tick: int, dependencies: tuple[WaitDependency, ...],
        plan: YieldPlan | None, moves: tuple[MoveIntent, ...],
        objectives: Mapping[str, Objective],
    ) -> tuple[DeadlockEvent, ...]:
        """Confirm persistent cycles and count only verified progress after a yield."""
        cycles = set(detect_cycles(dependencies))
        events: list[DeadlockEvent] = []
        self._awaiting_observation = None
        recovery = self._active
        if recovery is not None and plan is not None:
            reached = len(plan.route) == 1 or any(
                move.robot_id == plan.robot_id and move.target == recovery.refuge for move in moves
            )
            peers_advanced = any(
                move.robot_id in recovery.members and move.robot_id != recovery.robot_id
                for move in moves
            )
            still_cyclic = any(set(recovery.members).issubset(cycle) for cycle in cycles)
            if not self._unchanged(recovery, objectives):
                events.append(self._interrupt(recovery))
            elif reached and peers_advanced and not still_cyclic:
                self._resolved_count += 1
                self._active = None
                self._confirmed.pop(recovery.members, None)
                events.append(DeadlockEvent("resolved", recovery.members, recovery.robot_id, recovery.refuge))
            elif len(plan.route) == 1:
                # The held robot emitted no wait, so observe the group again
                # under normal routing before discarding an unverified cycle.
                events.append(self._interrupt(recovery))
                self._awaiting_observation = recovery.members

        active_members = self._active.members if self._active is not None else None
        consecutive = self._last_tick is not None and tick == self._last_tick + 1
        for members in tuple(self._confirmed):
            if members not in cycles and members not in (active_members, self._awaiting_observation):
                del self._confirmed[members]
        for members in sorted(cycles):
            if members in self._confirmed or (consecutive and members in self._previous):
                if members not in self._confirmed:
                    events.append(DeadlockEvent("detected", members))
                self._confirmed[members] = tuple(
                    item for item in dependencies if item.intent.robot_id in members and item.blocker in members
                )
        self._attempted.intersection_update(self._confirmed)
        self._previous = cycles
        self._last_tick = tick
        return tuple(events)
