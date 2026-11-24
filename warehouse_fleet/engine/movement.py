"""Central arbitration using start-of-tick occupancy and destination grants."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..domain.grid import CellKind, Layer, Location, Position, Warehouse
from ..domain.robots import Robot, RobotState, can_enter
from .charging import ChargingManager
from .navigation import iterative_route

INSUFFICIENT_RESERVE = "step would leave insufficient energy to reach a dock"
UNSAFE_DOCK_ROUTE = "step cannot reach the claimed dock with remaining energy"


@dataclass(frozen=True, slots=True)
class MoveIntent:
    robot_id: str
    layer: Layer
    source: Location
    target: Location
    priority: int = 0
    energy_cost: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.robot_id, str) or not self.robot_id.strip():
            raise ValueError("robot ID must be a nonblank string")
        if not isinstance(self.layer, Layer):
            raise TypeError("move layer must be a Layer")
        if not isinstance(self.source, Location) or not isinstance(self.target, Location):
            raise TypeError("move endpoints must be Locations")
        if type(self.priority) is not int:
            raise TypeError("move priority must be an integer")
        if type(self.energy_cost) is not int or self.energy_cost <= 0:
            raise ValueError("move cost must be a positive integer")


@dataclass(frozen=True, slots=True)
class MoveDecision:
    intent: MoveIntent
    reason: str | None = None
    blocker_id: str | None = None

    @property
    def approved(self) -> bool:
        return self.reason is None


class MovementCoordinator:
    """Reserve and commit moves with at most one retry round per tick."""

    def __init__(self, warehouse: Warehouse, *, charging: ChargingManager | None = None) -> None:
        self._warehouse = warehouse
        self._charging = ChargingManager(warehouse) if charging is None else charging
        self._last_tick = -1
        self._active = False
        self._round = 0
        self._robots: dict[str, Robot] = {}
        self._starts: dict[str, Position] = {}
        self._occupancy: dict[Position, str] = {}
        self._claims: dict[Location, str] = {}
        self._reservations: dict[Position, str] = {}
        self._grants: list[MoveIntent] = []
        self._refused: dict[str, MoveIntent] = {}

    def begin_tick(
        self, tick: int, robots: Iterable[Robot], *, dock_claims: Mapping[Location, str] | None = None
    ) -> None:
        """Snapshot fleet positions and externally managed exclusive dock claims."""
        if self._active:
            raise RuntimeError("commit the active movement tick before starting another")
        if type(tick) is not int or tick <= self._last_tick:
            raise ValueError("tick must be a nonnegative integer greater than the previous tick")
        fleet: dict[str, Robot] = {}
        occupancy: dict[Position, str] = {}
        occupied_docks: set[Location] = set()
        for robot in sorted(robots, key=lambda item: item.id):
            if robot.id in fleet:
                raise ValueError(f"duplicate robot ID {robot.id!r}")
            if not can_enter(self._warehouse, robot, robot.location, dock_goal=robot.location):
                raise ValueError(f"invalid starting position for {robot.id!r}")
            if robot.position in occupancy or robot.location in occupied_docks:
                raise ValueError(f"conflicting starting position for {robot.id!r}")
            if self._warehouse.kind_at(robot.location) is CellKind.DOCK:
                occupied_docks.add(robot.location)
            fleet[robot.id] = robot
            occupancy[robot.position] = robot.id

        claims = {} if dock_claims is None else self._validate_claims(dock_claims, fleet)
        self._robots = fleet
        self._starts = {robot_id: robot.position for robot_id, robot in fleet.items()}
        self._occupancy = occupancy
        self._claims = claims
        self._round = 0
        self._last_tick = tick
        self._active = True

    def _validate_claims(
        self, dock_claims: Mapping[Location, str], fleet: Mapping[str, Robot]
    ) -> dict[Location, str]:
        claims = dict(dock_claims)
        claimants: set[str] = set()
        for dock, claimant in claims.items():
            if self._warehouse.cells.get(dock) is not CellKind.DOCK or claimant not in fleet:
                raise ValueError("dock claims must identify a warehouse dock and a fleet robot")
            if claimant in claimants:
                raise ValueError(f"robot {claimant!r} has more than one dock claim")
            claimants.add(claimant)
        return claims

    def request(
        self, intents: Iterable[MoveIntent], *, dock_claims: Mapping[Location, str] | None = None
    ) -> tuple[MoveDecision, ...]:
        """Arbitrate primary requests, then optionally submit refused robots' alternatives.

        Lower priority values go first. Robot ID breaks ties within each round.
        """
        if not self._active or self._round == 2:
            raise RuntimeError("movement requests require an active tick with a round remaining")
        ordered = sorted(intents, key=lambda intent: (intent.priority, intent.robot_id))
        if len({intent.robot_id for intent in ordered}) != len(ordered):
            raise ValueError("submit at most one intent per robot per round")
        if self._round == 1:
            if dock_claims is not None:
                raise ValueError("dock claims can only be supplied before primary arbitration")
            for intent in ordered:
                earlier = self._refused.get(intent.robot_id)
                if (earlier is None or intent.source != earlier.source
                        or intent.layer is not earlier.layer or intent.target == earlier.target
                        or intent.priority != earlier.priority or intent.energy_cost != earlier.energy_cost):
                    raise ValueError("alternates must change only the target of a refused request")

        if dock_claims is not None:
            self._claims = self._validate_claims(dock_claims, self._robots)
        decisions = tuple(self._decide(intent) for intent in ordered)
        self._refused = {
            decision.intent.robot_id: decision.intent for decision in decisions if not decision.approved
        }
        self._round += 1
        return decisions

    def _decide(self, intent: MoveIntent) -> MoveDecision:
        robot = self._robots.get(intent.robot_id)
        if robot is None:
            return MoveDecision(intent, "unknown robot")
        start = Position(intent.source, intent.layer)
        if self._starts[intent.robot_id] != start or robot.position != start:
            return MoveDecision(intent, "source or layer does not match the starting pose")
        try:
            robot.validate_move(intent.target, energy_cost=intent.energy_cost)
        except (TypeError, ValueError) as error:
            if (robot.energy is not None and intent.energy_cost == robot.energy.move_cost
                    and intent.energy_cost > robot.battery):
                reason = UNSAFE_DOCK_ROUTE if robot.state is RobotState.TO_CHARGE else INSUFFICIENT_RESERVE
                return MoveDecision(intent, reason)
            return MoveDecision(intent, str(error))
        target = Position(intent.target, intent.layer)
        kind = self._warehouse.cells.get(intent.target)
        if not can_enter(self._warehouse, robot, intent.target, dock_goal=intent.target):
            return MoveDecision(intent, "destination terrain is inaccessible")
        if kind is CellKind.DOCK and self._claims.get(intent.target) != robot.id:
            return MoveDecision(intent, "dock claim required", self._claims.get(intent.target))

        if robot.energy is not None:
            remaining = robot.battery - intent.energy_cost
            if robot.state is RobotState.TO_CHARGE:
                dock = next((cell for cell, owner in self._claims.items() if owner == robot.id), None)
                if dock is None:
                    return MoveDecision(intent, "dock claim required for charging travel")
                route = iterative_route(self._warehouse, robot, intent.target, dock)
                if route is None or (len(route) - 1) * intent.energy_cost > remaining:
                    return MoveDecision(intent, UNSAFE_DOCK_ROUTE)
            elif not self._charging.can_escape(robot, intent.target, remaining):
                return MoveDecision(intent, INSUFFICIENT_RESERVE)

        positions = (target,)
        if kind is CellKind.DOCK:
            positions = tuple(Position(intent.target, layer) for layer in Layer)
        for position in positions:
            if position in self._occupancy:
                return MoveDecision(intent, "occupied at start of tick", self._occupancy[position])
            if position in self._reservations:
                return MoveDecision(intent, "destination reserved", self._reservations[position])
        self._reservations[target] = robot.id
        self._grants.append(intent)
        return MoveDecision(intent)

    def commit_batch(self) -> tuple[MoveIntent, ...]:
        """Preflight the batch before applying any approved pose or energy changes."""
        if not self._active:
            raise RuntimeError("no active movement tick to commit")
        try:
            for robot_id, robot in self._robots.items():
                if robot.position != self._starts[robot_id]:
                    raise ValueError(f"position of {robot_id!r} changed outside the coordinator")
            for intent in self._grants:
                self._robots[intent.robot_id].validate_move(intent.target, energy_cost=intent.energy_cost)
            for intent in self._grants:
                self._robots[intent.robot_id].commit_move(intent.target, energy_cost=intent.energy_cost)
            return tuple(self._grants)
        finally:
            self._active = False
            self._robots.clear()
            self._starts.clear()
            self._occupancy.clear()
            self._claims.clear()
            self._reservations.clear()
            self._grants.clear()
            self._refused.clear()
