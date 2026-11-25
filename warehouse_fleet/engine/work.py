"""A single tick connecting energy management, dispatch, movement and service."""

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace

from ..domain.grid import Location
from ..domain.orders import Assignment, OrderKind, OrderQueue, OrderRecord, OrderStatus
from ..domain.robots import Robot, RobotState
from .charging import ChargingManager
from .deadlock import Cycle, DeadlockEvent, DeadlockResolver, Objective, YieldPlan, wait_dependencies
from .dispatch import Dispatcher, route_to_work
from .events import Event, EventLog, coordinates
from .faults import FaultEvent, FaultManager, FaultPhase, FaultSettings
from .movement import (
    INSUFFICIENT_RESERVE,
    UNSAFE_DOCK_ROUTE,
    MoveDecision,
    MoveIntent,
    MovementCoordinator,
)
from .navigation import Route, iterative_route


@dataclass(frozen=True, slots=True)
class WorkStep:
    assignments: tuple[Assignment, ...]
    moves: tuple[MoveIntent, ...]
    services: tuple[OrderRecord, ...]
    faults: tuple[FaultEvent, ...] = ()
    repaired: tuple[str, ...] = ()
    deadlocks: tuple[DeadlockEvent, ...] = ()
    events: tuple[Event, ...] = ()


class OrderWork:
    """Run one explicitly numbered tick of order work for a fixed fleet."""

    def __init__(
        self, queue: OrderQueue, robots: Iterable[Robot], *,
        faults: FaultSettings | None = None, seed: int | None = None,
    ) -> None:
        self._queue = queue
        self._robots = tuple(sorted(robots, key=lambda robot: robot.id))
        self._by_id = {robot.id: robot for robot in self._robots}
        if len(self._by_id) != len(self._robots):
            raise ValueError("order-work fleet contains duplicate robot IDs")
        self._dispatcher = Dispatcher()
        self._charging = ChargingManager(queue.warehouse)
        self._movement = MovementCoordinator(queue.warehouse, charging=self._charging)
        self._deadlock = DeadlockResolver(queue.warehouse)
        if faults is not None and seed is None:
            raise ValueError("an integer seed is required when fault settings are supplied")
        if seed is not None and type(seed) is not int:
            raise ValueError("fault seed must be an integer")
        self._faults = FaultManager(faults, seed=seed) if faults is not None and seed is not None else None

    @property
    def dock_claims(self) -> Mapping[Location, str]:
        return self._charging.claims

    @property
    def unresolved_deadlocks(self) -> tuple[tuple[str, ...], ...]:
        return self._deadlock.unresolved

    @property
    def deadlocks_resolved(self) -> int:
        return self._deadlock.resolved_count

    def _interrupt_for_charge(
        self, robot: Robot, tick: int, events: EventLog, phase: int, reason: str
    ) -> None:
        record = self._queue.active_for(robot.id)
        if record is not None and record.assignment is not None:
            if self._queue.release(record.assignment, robot, tick=tick):
                events.record_release(phase, self._queue.record(record.order.id), reason)
        robot.transition(RobotState.NEEDS_DOCK)

    def _prepare_charging(self, tick: int, events: EventLog) -> set[str]:
        newly_charged: set[str] = set()
        for robot in self._robots:
            if robot.energy is not None and robot.state is RobotState.CHARGING:
                before = robot.battery
                full = self._charging.apply_charge(robot)
                if robot.battery > before:
                    events.emit(2, "charge", robot_id=robot.id, dock=coordinates(robot.location),
                                energy_added=robot.battery - before, battery=robot.battery)
                if full:
                    robot.transition(RobotState.IDLE)
                    self._charging.release_claim(robot.id)
                    newly_charged.add(robot.id)
                    events.emit(2, "charge_complete", robot_id=robot.id, battery=robot.battery)

        for robot in self._robots:
            if robot.is_low and robot.state in (RobotState.IDLE, RobotState.WORKING):
                self._interrupt_for_charge(robot, tick, events, 2, "low_battery")
            if robot.energy is not None and robot.state is RobotState.NEEDS_DOCK:
                dock = self._charging.request_dock(robot, self._robots)
                if dock is not None:
                    state = RobotState.CHARGING if robot.location == dock else RobotState.TO_CHARGE
                    robot.transition(state)
                    events.emit(2, "dock_claimed", robot_id=robot.id, dock=coordinates(dock))
        return newly_charged

    def _lose_claim(self, robot: Robot) -> None:
        self._charging.release_claim(robot.id)
        robot.transition(RobotState.NEEDS_DOCK)

    def _travel_route(self, robot: Robot, *, excluded: Set[Location] = frozenset()) -> Route | None:
        route = self._charging.route_to_claim(robot, excluded=excluded)
        settings = robot.energy
        if route is None:
            if not excluded:
                self._lose_claim(robot)
            return None
        if settings is None or (len(route) - 1) * settings.move_cost > robot.battery:
            self._lose_claim(robot)
            return None
        return route

    def _work_route(
        self, robot: Robot, record: OrderRecord, *, excluded: Set[Location] = frozenset()
    ) -> Route | None:
        warehouse = self._queue.warehouse
        if robot.energy is not None:
            route = route_to_work(
                warehouse, robot, record, excluded=excluded,
                feasible_route=lambda path: self._charging.work_route_is_safe(robot, path, robot.battery),
            )
            if route is not None:
                return route
        # The movement coordinator checks reserve for the actual step. A detour
        # that preserves reserve may cross the low threshold after commitment.
        return route_to_work(warehouse, robot, record, excluded=excluded)

    def _apply_energy_denial(self, decision: MoveDecision, tick: int, events: EventLog) -> None:
        robot = self._by_id[decision.intent.robot_id]
        if decision.reason == INSUFFICIENT_RESERVE and robot.state is RobotState.WORKING:
            self._interrupt_for_charge(robot, tick, events, 3, "insufficient_reserve")
        elif decision.reason == UNSAFE_DOCK_ROUTE and robot.state is RobotState.TO_CHARGE:
            self._lose_claim(robot)

    def _objectives(self, *, include_arrivals: bool = False) -> dict[str, Objective]:
        objectives: dict[str, Objective] = {}
        for robot in self._robots:
            if robot.state is RobotState.WORKING:
                record = self._queue.active_for(robot.id)
                if record is not None and record.assignment is not None:
                    objectives[robot.id] = (record.assignment, record.status)
            elif robot.state is RobotState.TO_CHARGE or (
                include_arrivals and robot.state is RobotState.CHARGING
            ):
                dock = self._charging.dock_for(robot.id)
                if dock is not None:
                    objectives[robot.id] = dock
        return objectives

    @staticmethod
    def _move_cost(robot: Robot) -> int:
        return robot.energy.move_cost if robot.energy is not None else 1

    def _can_continue(
        self, robot: Robot, start: Location, remaining: int, *, excluded: Set[Location] = frozenset()
    ) -> bool:
        warehouse = self._queue.warehouse
        if robot.state is RobotState.TO_CHARGE:
            dock = self._charging.dock_for(robot.id)
            onward = None if dock is None else iterative_route(
                warehouse, robot, start, dock, excluded=excluded
            )
            return onward is not None and (len(onward) - 1) * self._move_cost(robot) <= remaining
        record = self._queue.active_for(robot.id)
        if robot.state is not RobotState.WORKING or record is None:
            return False
        return route_to_work(
            warehouse, robot, record, start=start, excluded=excluded,
            feasible_route=lambda path: self._charging.work_route_is_safe(robot, path, remaining),
        ) is not None

    def _safe_yield(self, robot: Robot, route: Route, members: Cycle) -> bool:
        remaining = robot.battery - (len(route) - 1) * self._move_cost(robot)
        if remaining < 0:
            return False
        if (robot.state is RobotState.WORKING
                and not self._charging.work_route_is_safe(robot, route, robot.battery)):
            return False
        refuge = route[-1]
        if not self._can_continue(robot, refuge, remaining):
            return False
        # A refuge must leave the other members a route around the occupied cell
        # while the yielding robot holds it.
        for robot_id in members:
            peer = self._by_id[robot_id]
            if (peer.id != robot.id and peer.layer is robot.layer
                    and not self._can_continue(peer, peer.location, peer.battery, excluded={refuge})):
                return False
        return True

    def _would_block_yield(
        self, robot: Robot, target: Location, plan: YieldPlan | None
    ) -> bool:
        return (
            plan is not None and robot.id in plan.members
            and robot.layer is self._by_id[plan.robot_id].layer and target in plan.route[1:]
        )

    def step(self, tick: int) -> WorkStep:
        queue = self._queue
        if type(tick) is not int or tick < queue.latest_tick:
            raise ValueError("work tick must be an integer at or after the latest queue update")
        events = EventLog(tick)
        self._movement.begin_tick(tick, self._robots)
        fault_phase = (self._faults.apply(tick, self._robots, queue, self._charging, events=events)
                       if self._faults is not None else FaultPhase())
        newly_charged = self._prepare_charging(tick, events)
        plan = self._dispatcher.plan(
            queue, (robot for robot in self._robots if robot.id not in newly_charged), self._charging
        )
        for robot_id in plan.needs_charge:
            self._interrupt_for_charge(self._by_id[robot_id], tick, events, 2, "dispatch_reserve")

        assignments: list[Assignment] = []
        routes: dict[str, Route | None] = {}
        for proposal in plan.assignments:
            robot = self._by_id[proposal.robot_id]
            assignment = queue.assign(proposal.order_id, robot, tick=tick)
            assignments.append(assignment)
            robot.transition(RobotState.WORKING)
            routes[robot.id] = proposal.route
            events.emit(2, "assignment", robot_id=robot.id, order_id=assignment.order_id,
                        generation=assignment.generation)

        active = {
            robot.id: record
            for robot in self._robots
            if robot.state is RobotState.WORKING
            and (record := queue.active_for(robot.id)) is not None
        }
        yield_plan, deadlock_events = self._deadlock.propose_yield(
            self._by_id, self._objectives(), self._safe_yield
        )
        for event in deadlock_events:
            self._record_deadlock(events, 3, event)
        yielding = yield_plan.robot_id if yield_plan is not None else None
        intents = []
        for robot in self._robots:
            if robot.id == yielding:
                continue
            if robot.state is RobotState.TO_CHARGE:
                route = self._travel_route(robot)
            elif robot.id in active:
                if robot.id not in routes:
                    routes[robot.id] = self._work_route(robot, active[robot.id])
                route = routes[robot.id]
            else:
                continue
            if (route is not None and len(route) > 1
                    and not self._would_block_yield(robot, route[1], yield_plan)):
                cost = self._move_cost(robot)
                intents.append(MoveIntent(robot.id, robot.layer, robot.location, route[1], energy_cost=cost))
        if yield_plan is not None and len(yield_plan.route) > 1:
            robot = self._by_id[yield_plan.robot_id]
            priority = min((intent.priority for intent in intents), default=0) - 1
            intents.append(MoveIntent(
                robot.id, robot.layer, robot.location, yield_plan.route[1],
                priority=priority, energy_cost=self._move_cost(robot),
            ))

        alternates = []
        primary = self._movement.request(intents, dock_claims=self.dock_claims)
        for decision in primary:
            if decision.approved:
                continue
            self._apply_energy_denial(decision, tick, events)
            if decision.blocker_id is None or decision.intent.robot_id == yielding:
                continue
            intent = decision.intent
            robot = self._by_id[intent.robot_id]
            excluded = {intent.target}
            if robot.state is RobotState.TO_CHARGE:
                route = self._travel_route(robot, excluded=excluded)
            elif robot.id in active and robot.state is RobotState.WORKING:
                route = self._work_route(robot, active[robot.id], excluded=excluded)
                if route is not None:
                    routes[robot.id] = route
            else:
                continue
            if (route is not None and len(route) > 1
                    and not self._would_block_yield(robot, route[1], yield_plan)):
                alternates.append(replace(intent, target=route[1]))
        alternate_decisions = self._movement.request(alternates) if alternates else ()
        for decision in alternate_decisions:
            if not decision.approved:
                self._apply_energy_denial(decision, tick, events)
        moves = self._movement.commit_batch()
        for intent in moves:
            events.emit(3, "move", robot_id=intent.robot_id, layer=intent.layer.value,
                        source=coordinates(intent.source), target=coordinates(intent.target),
                        energy_cost=intent.energy_cost, battery=self._by_id[intent.robot_id].battery)
        for intent in moves:
            robot = self._by_id[intent.robot_id]
            if robot.state is RobotState.TO_CHARGE and self._charging.dock_for(robot.id) == robot.location:
                robot.transition(RobotState.CHARGING)
                events.emit(4, "dock_arrival", robot_id=robot.id, dock=coordinates(robot.location))
            elif robot.state is RobotState.WORKING and robot.is_low:
                self._interrupt_for_charge(robot, tick, events, 4, "low_battery")

        eligible = self._objectives()
        dependencies = wait_dependencies(
            primary + alternate_decisions, moves, (robot_id for robot_id in eligible if robot_id != yielding)
        )
        movement_objectives = self._objectives(include_arrivals=True)
        services = []
        for robot_id, record in active.items():
            if robot_id == yielding:
                continue
            robot = self._by_id[robot_id]
            route = routes[robot_id]
            if (robot.state is not RobotState.WORKING or route is None
                    or robot.location != route[-1] or record.assignment is None):
                continue
            if record.order.kind is OrderKind.PARCEL and record.status is OrderStatus.ASSIGNED:
                services.append(queue.pickup(record.assignment, robot, tick=tick))
                event_type = "pickup"
            else:
                services.append(queue.complete(record.assignment, robot, tick=tick))
                robot.transition(RobotState.IDLE)
                event_type = "delivery" if record.order.kind is OrderKind.PARCEL else "scan"
            events.emit(4, event_type, robot_id=robot.id, order_id=record.order.id,
                        location=coordinates(robot.location))
        observed = self._deadlock.observe_progress(
            tick, dependencies, yield_plan, moves, movement_objectives
        )
        for event in observed:
            self._record_deadlock(events, 5, event)
        return WorkStep(tuple(assignments), moves, tuple(services), fault_phase.faults,
                        fault_phase.repaired, deadlock_events + observed, events.snapshot())

    @staticmethod
    def _record_deadlock(events: EventLog, phase: int, event: DeadlockEvent) -> None:
        refuge = None if event.refuge is None else coordinates(event.refuge)
        events.emit(phase, f"deadlock_{event.kind}", members=event.members,
                    robot_id=event.robot_id, refuge=refuge)
