"""Persistent dock claims and static energy feasibility."""

from collections.abc import Iterable, Iterator, Mapping, Set
from types import MappingProxyType

from ..domain.grid import CellKind, Location, Warehouse
from ..domain.robots import Robot, RobotState
from .navigation import Route, iterative_route


class ChargingManager:
    def __init__(self, warehouse: Warehouse) -> None:
        self._warehouse = warehouse
        self._docks = tuple(sorted(
            (cell for cell, kind in warehouse.cells.items() if kind is CellKind.DOCK),
            key=lambda cell: (cell.row, cell.column),
        ))
        self._claims: dict[Location, str] = {}

    @property
    def claims(self) -> Mapping[Location, str]:
        return MappingProxyType(self._claims.copy())

    def dock_for(self, robot_id: str) -> Location | None:
        return next((dock for dock, claimant in self._claims.items() if claimant == robot_id), None)

    def _dock_routes(
        self, robot: Robot, start: Location, docks: Iterable[Location]
    ) -> Iterator[Route]:
        for dock in docks:
            route = iterative_route(self._warehouse, robot, start, dock)
            if route is not None:
                yield route

    def can_escape(self, robot: Robot, start: Location, remaining: int) -> bool:
        """Check static reserve independently of temporary occupancy and claims."""
        settings = robot.energy
        if settings is None:
            return True
        if remaining < 0:
            return False
        return any(
            (len(route) - 1) * settings.move_cost <= remaining
            for route in self._dock_routes(robot, start, self._docks)
        )

    def work_route_is_safe(self, robot: Robot, route: Route, energy: int) -> bool:
        settings = robot.energy
        if settings is None:
            return True
        return all(
            (remaining := energy - steps * settings.move_cost) >= settings.low_threshold
            and self.can_escape(robot, cell, remaining)
            for steps, cell in enumerate(route[1:], start=1)
        )

    def request_dock(self, robot: Robot, fleet: Iterable[Robot]) -> Location | None:
        """Claim the nearest reachable, affordable and physically available dock."""
        settings = robot.energy
        if settings is None or robot.state is not RobotState.NEEDS_DOCK:
            raise ValueError("dock requests require a configured robot that needs charging")
        existing = self.dock_for(robot.id)
        if existing is not None:
            return existing
        occupied = {other.location for other in fleet if other.id != robot.id}
        candidates = (dock for dock in self._docks if dock not in occupied and dock not in self._claims)
        route = min(
            (route for route in self._dock_routes(robot, robot.location, candidates)
             if (len(route) - 1) * settings.move_cost <= robot.battery),
            key=len, default=None,
        )
        if route is None:
            return None
        dock = route[-1]
        self._claims[dock] = robot.id
        return dock

    def route_to_claim(self, robot: Robot, *, excluded: Set[Location] = frozenset()) -> Route | None:
        dock = self.dock_for(robot.id)
        if dock is None:
            return None
        return iterative_route(self._warehouse, robot, robot.location, dock, excluded=excluded)

    def release_claim(self, robot_id: str) -> None:
        dock = self.dock_for(robot_id)
        if dock is not None:
            del self._claims[dock]

    def apply_charge(self, robot: Robot) -> bool:
        """Charge a robot at its claimed dock and report whether it is full."""
        if robot.energy is None or self._claims.get(robot.location) != robot.id:
            raise ValueError("charging requires a configured robot at its claimed dock")
        robot.accept_charge(robot.energy.charge_rate)
        return robot.battery == robot.capacity
