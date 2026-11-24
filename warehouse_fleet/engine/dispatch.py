"""FIFO dispatch ranked by shortest feasible route to the next work position."""

from collections.abc import Iterable, Iterator, Set
from dataclasses import dataclass

from ..domain.grid import Location, Warehouse
from ..domain.orders import OrderKind, OrderQueue, OrderRecord, OrderStatus, service_locations
from ..domain.robots import Robot, RobotState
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
) -> Route | None:
    """Find the shortest next leg that still allows the order to be completed."""
    order = record.order
    if order.kind is OrderKind.SCAN:
        goals = service_locations(warehouse, robot, order, order.source)
        return min(_routes_to(warehouse, robot, robot.location, goals, excluded), key=len, default=None)

    if order.destination is None:
        raise ValueError("parcel is missing its destination")
    destinations = service_locations(warehouse, robot, order, order.destination)
    if record.status is OrderStatus.IN_PROGRESS:
        return min(_routes_to(warehouse, robot, robot.location, destinations, excluded),
                   key=len, default=None)
    if record.cargo_location is None:
        return None
    pickups = service_locations(warehouse, robot, order, record.cargo_location,
                                dropped=record.cargo_dropped)
    reachable_pickups = _routes_to(warehouse, robot, robot.location, pickups, excluded)
    feasible = (
        route for route in reachable_pickups
        if next(_routes_to(warehouse, robot, route[-1], destinations), None) is not None
    )
    return min(feasible, key=len, default=None)


@dataclass(frozen=True, slots=True)
class AssignmentProposal:
    order_id: str
    robot_id: str
    route: Route


class Dispatcher:
    def propose_assignments(
        self, queue: OrderQueue, robots: Iterable[Robot]
    ) -> tuple[AssignmentProposal, ...]:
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
        for record in queue.pending_snapshot():
            candidates: list[tuple[int, int, str, Route]] = []
            for robot in available.values():
                if record.order.can_be_serviced_by(robot):
                    route = route_to_work(queue.warehouse, robot, record)
                    if route is not None:
                        candidates.append((len(route), robot.dispatch_preference(), robot.id, route))
            if candidates:
                _, _, robot_id, route = min(candidates)
                proposals.append(AssignmentProposal(record.order.id, robot_id, route))
                del available[robot_id]
            if not available:
                break
        return tuple(proposals)
