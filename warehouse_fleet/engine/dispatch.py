"""FIFO dispatch ranked by shortest feasible route to the next work position."""

from collections.abc import Callable, Iterable, Iterator, Set
from dataclasses import dataclass

from ..domain.grid import Location, Warehouse
from ..domain.orders import OrderKind, OrderQueue, OrderRecord, OrderStatus, service_locations
from ..domain.robots import Robot, RobotState
from .charging import ChargingManager
from .navigation import Route, iterative_route


def _routes_to(
    warehouse: Warehouse, robot: Robot, start: Location, goals: Iterable[Location],
    excluded: Set[Location] = frozenset(),
) -> Iterator[Route]:
    for goal in goals:
        route = iterative_route(warehouse, robot, start, goal, excluded=excluded)
        if route is not None:
            yield route


def route_to_work(
    warehouse: Warehouse, robot: Robot, record: OrderRecord, *,
    excluded: Set[Location] = frozenset(),
    feasible_route: Callable[[Route], bool] | None = None,
    start: Location | None = None,
) -> Route | None:
    """Find the shortest next leg that still allows the order to be completed."""
    order = record.order
    start = robot.location if start is None else start
    if order.kind is OrderKind.SCAN:
        goals = service_locations(warehouse, robot, order, order.source)
        routes = _routes_to(warehouse, robot, start, goals, excluded)
        return min(filter(feasible_route, routes), key=len, default=None)

    if order.destination is None:
        raise ValueError("parcel is missing its destination")
    destinations = service_locations(warehouse, robot, order, order.destination)
    if record.status is OrderStatus.IN_PROGRESS:
        routes = _routes_to(warehouse, robot, start, destinations, excluded)
        return min(filter(feasible_route, routes), key=len, default=None)
    if record.cargo_location is None:
        return None
    pickups = service_locations(warehouse, robot, order, record.cargo_location,
                                dropped=record.cargo_dropped)
    reachable_pickups = _routes_to(warehouse, robot, start, pickups, excluded)
    feasible = (
        route for route in reachable_pickups
        if any(
            feasible_route is None or feasible_route(route + delivery[1:])
            for delivery in _routes_to(warehouse, robot, route[-1], destinations)
        )
    )
    return min(feasible, key=len, default=None)


@dataclass(frozen=True, slots=True)
class AssignmentProposal:
    order_id: str
    robot_id: str
    route: Route


@dataclass(frozen=True, slots=True)
class DispatchPlan:
    assignments: tuple[AssignmentProposal, ...]
    needs_charge: tuple[str, ...]


class Dispatcher:
    def propose_assignments(
        self, queue: OrderQueue, robots: Iterable[Robot]
    ) -> tuple[AssignmentProposal, ...]:
        return self.plan(queue, robots, ChargingManager(queue.warehouse)).assignments

    def plan(
        self, queue: OrderQueue, robots: Iterable[Robot], charging: ChargingManager
    ) -> DispatchPlan:
        """Consider pending work in FIFO order, leaving unavailable orders in place."""
        available: dict[str, Robot] = {}
        seen: set[str] = set()
        for robot in robots:
            if robot.id in seen:
                raise ValueError(f"duplicate robot ID {robot.id!r} in dispatch fleet")
            seen.add(robot.id)
            if robot.state is RobotState.IDLE and queue.active_for(robot.id) is None:
                available[robot.id] = robot

        proposals: list[AssignmentProposal] = []
        needs_charge: set[str] = set()
        for record in queue.pending_snapshot():
            candidates: list[tuple[int, int, str, Route]] = []
            for robot in available.values():
                if robot.id in needs_charge or not record.order.can_be_serviced_by(robot):
                    continue
                route = route_to_work(
                    queue.warehouse, robot, record,
                    feasible_route=lambda path: charging.work_route_is_safe(robot, path, robot.battery),
                )
                if route is not None:
                    candidates.append((len(route), robot.dispatch_preference(), robot.id, route))
                elif robot.energy is not None and robot.battery < robot.capacity:
                    full_route = route_to_work(
                        queue.warehouse, robot, record,
                        feasible_route=lambda path: charging.work_route_is_safe(robot, path, robot.capacity),
                    )
                    if full_route is not None:
                        needs_charge.add(robot.id)
            if candidates:
                _, _, robot_id, route = min(candidates)
                proposals.append(AssignmentProposal(record.order.id, robot_id, route))
                del available[robot_id]
            if needs_charge.issuperset(available):
                break
        return DispatchPlan(tuple(proposals), tuple(sorted(needs_charge)))
