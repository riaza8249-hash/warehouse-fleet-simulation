"""A single tick connecting energy management, dispatch, movement and service."""

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace

from ..domain.grid import Location
from ..domain.orders import Assignment, OrderKind, OrderQueue, OrderRecord, OrderStatus
from ..domain.robots import Robot, RobotState
from .charging import ChargingManager
from .dispatch import Dispatcher, route_to_work
from .faults import FaultEvent, FaultManager, FaultPhase, FaultSettings
from .movement import (
    INSUFFICIENT_RESERVE,
    UNSAFE_DOCK_ROUTE,
    MoveDecision,
    MoveIntent,
    MovementCoordinator,
)
from .navigation import Route


@dataclass(frozen=True, slots=True)
class WorkStep:
    assignments: tuple[Assignment, ...]
    moves: tuple[MoveIntent, ...]
    services: tuple[OrderRecord, ...]
    faults: tuple[FaultEvent, ...] = ()
    repaired: tuple[str, ...] = ()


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
        if faults is not None and seed is None:
            raise ValueError("an integer seed is required when fault settings are supplied")
        if seed is not None and type(seed) is not int:
            raise ValueError("fault seed must be an integer")
        self._faults = FaultManager(faults, seed=seed) if faults is not None and seed is not None else None

    @property
    def dock_claims(self) -> Mapping[Location, str]:
        return self._charging.claims

    def _interrupt_for_charge(self, robot: Robot, tick: int) -> None:
        record = self._queue.active_for(robot.id)
        if record is not None and record.assignment is not None:
            self._queue.release(record.assignment, robot, tick=tick)
        robot.transition(RobotState.NEEDS_DOCK)

    def _prepare_charging(self, tick: int) -> set[str]:
        newly_charged: set[str] = set()
        for robot in self._robots:
            if (robot.energy is not None and robot.state is RobotState.CHARGING
                    and self._charging.apply_charge(robot)):
                robot.transition(RobotState.IDLE)
                self._charging.release_claim(robot.id)
                newly_charged.add(robot.id)

        for robot in self._robots:
            if robot.is_low and robot.state in (RobotState.IDLE, RobotState.WORKING):
                self._interrupt_for_charge(robot, tick)
            if robot.energy is not None and robot.state is RobotState.NEEDS_DOCK:
                dock = self._charging.request_dock(robot, self._robots)
                if dock is not None:
                    state = RobotState.CHARGING if robot.location == dock else RobotState.TO_CHARGE
                    robot.transition(state)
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

    def _apply_energy_denial(self, decision: MoveDecision, tick: int) -> None:
        robot = self._by_id[decision.intent.robot_id]
        if decision.reason == INSUFFICIENT_RESERVE and robot.state is RobotState.WORKING:
            self._interrupt_for_charge(robot, tick)
        elif decision.reason == UNSAFE_DOCK_ROUTE and robot.state is RobotState.TO_CHARGE:
            self._lose_claim(robot)

    def step(self, tick: int) -> WorkStep:
        queue = self._queue
        if type(tick) is not int or tick < queue.latest_tick:
            raise ValueError("work tick must be an integer at or after the latest queue update")
        self._movement.begin_tick(tick, self._robots)
        fault_phase = (self._faults.apply(tick, self._robots, queue, self._charging)
                       if self._faults is not None else FaultPhase())
        newly_charged = self._prepare_charging(tick)
        plan = self._dispatcher.plan(
            queue, (robot for robot in self._robots if robot.id not in newly_charged), self._charging
        )
        for robot_id in plan.needs_charge:
            self._interrupt_for_charge(self._by_id[robot_id], tick)

        assignments: list[Assignment] = []
        routes: dict[str, Route | None] = {}
        for proposal in plan.assignments:
            robot = self._by_id[proposal.robot_id]
            assignments.append(queue.assign(proposal.order_id, robot, tick=tick))
            robot.transition(RobotState.WORKING)
            routes[robot.id] = proposal.route

        active = {
            robot.id: record
            for robot in self._robots
            if robot.state is RobotState.WORKING
            and (record := queue.active_for(robot.id)) is not None
        }
        intents = []
        for robot in self._robots:
            if robot.state is RobotState.TO_CHARGE:
                route = self._travel_route(robot)
            elif robot.id in active:
                if robot.id not in routes:
                    routes[robot.id] = self._work_route(robot, active[robot.id])
                route = routes[robot.id]
            else:
                continue
            if route is not None and len(route) > 1:
                cost = robot.energy.move_cost if robot.energy is not None else 1
                intents.append(MoveIntent(robot.id, robot.layer, robot.location, route[1], energy_cost=cost))

        alternates = []
        for decision in self._movement.request(intents, dock_claims=self.dock_claims):
            if decision.approved:
                continue
            self._apply_energy_denial(decision, tick)
            if decision.blocker_id is None:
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
            if route is not None and len(route) > 1:
                alternates.append(replace(intent, target=route[1]))
        if alternates:
            for decision in self._movement.request(alternates):
                if not decision.approved:
                    self._apply_energy_denial(decision, tick)
        moves = self._movement.commit_batch()
        for intent in moves:
            robot = self._by_id[intent.robot_id]
            if robot.state is RobotState.TO_CHARGE and self._charging.dock_for(robot.id) == robot.location:
                robot.transition(RobotState.CHARGING)
            elif robot.state is RobotState.WORKING and robot.is_low:
                self._interrupt_for_charge(robot, tick)

        services = []
        for robot_id, record in active.items():
            robot = self._by_id[robot_id]
            route = routes[robot_id]
            if (robot.state is not RobotState.WORKING or route is None
                    or robot.location != route[-1] or record.assignment is None):
                continue
            if record.order.kind is OrderKind.PARCEL and record.status is OrderStatus.ASSIGNED:
                services.append(queue.pickup(record.assignment, robot, tick=tick))
            else:
                services.append(queue.complete(record.assignment, robot, tick=tick))
                robot.transition(RobotState.IDLE)
        return WorkStep(tuple(assignments), moves, tuple(services), fault_phase.faults,
                        fault_phase.repaired)
