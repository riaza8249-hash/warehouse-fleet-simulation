"""Shared robot state and capability contract."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar, Literal

from .grid import CellKind, Layer, Location, Position, Warehouse


@dataclass(frozen=True, slots=True)
class EnergySettings:
    capacity: int
    starting_energy: int
    move_cost: int
    low_threshold: int
    charge_rate: int

    def __post_init__(self) -> None:
        if type(self.capacity) is not int or self.capacity <= 0:
            raise ValueError("capacity must be a positive integer")
        if type(self.starting_energy) is not int or not 0 <= self.starting_energy <= self.capacity:
            raise ValueError("starting_energy must be an integer between zero and capacity")
        if type(self.move_cost) is not int or self.move_cost <= 0:
            raise ValueError("move_cost must be a positive integer")
        if type(self.low_threshold) is not int or not 0 <= self.low_threshold <= self.capacity:
            raise ValueError("low_threshold must be an integer between zero and capacity")
        if type(self.charge_rate) is not int or self.charge_rate <= 0:
            raise ValueError("charge_rate must be a positive integer")


class RobotState(Enum):
    IDLE = "idle"
    WORKING = "working"
    NEEDS_DOCK = "needs_dock"
    TO_CHARGE = "to_charge"
    CHARGING = "charging"
    FAULTED = "faulted"


_TRANSITIONS = {
    RobotState.IDLE: frozenset({RobotState.WORKING, RobotState.NEEDS_DOCK, RobotState.FAULTED}),
    RobotState.WORKING: frozenset({RobotState.IDLE, RobotState.NEEDS_DOCK, RobotState.FAULTED}),
    RobotState.NEEDS_DOCK: frozenset({RobotState.TO_CHARGE, RobotState.CHARGING, RobotState.FAULTED}),
    RobotState.TO_CHARGE: frozenset({RobotState.NEEDS_DOCK, RobotState.CHARGING, RobotState.FAULTED}),
    RobotState.CHARGING: frozenset({RobotState.IDLE, RobotState.FAULTED}),
    RobotState.FAULTED: frozenset({RobotState.IDLE, RobotState.NEEDS_DOCK}),
}


class Robot(ABC):
    """Own a robot's pose, battery and activity state."""

    START_LAYER: ClassVar[Layer | None] = None

    def __init__(
        self, robot_id: str, position: Position, *,
        capacity: int | None = None, battery: int | None = None, energy: EnergySettings | None = None,
    ) -> None:
        if not isinstance(robot_id, str) or not robot_id.strip():
            raise ValueError("robot ID must be a nonblank string")
        if not isinstance(position, Position):
            raise TypeError("position must be a Position")
        if self.START_LAYER is not None and position.layer is not self.START_LAYER:
            raise ValueError(f"{type(self).__name__} requires the {self.START_LAYER.value} layer")
        if energy is not None:
            if not isinstance(energy, EnergySettings):
                raise TypeError("energy must be EnergySettings")
            if capacity is not None or battery is not None:
                raise ValueError("energy already specifies capacity and starting battery")
            capacity, battery = energy.capacity, energy.starting_energy
        if type(capacity) is not int or capacity <= 0:
            raise ValueError("capacity must be a positive integer")
        if type(battery) is not int or not 0 <= battery <= capacity:
            raise ValueError("battery must be an integer between zero and capacity")
        self._id = robot_id
        self._position = position
        self._capacity = capacity
        self._battery = battery
        self._energy = energy
        self._state = RobotState.NEEDS_DOCK if self.is_low else RobotState.IDLE

    @property
    def id(self) -> str:
        return self._id

    @property
    def position(self) -> Position:
        return self._position

    @property
    def location(self) -> Location:
        return self.position.location

    @property
    def layer(self) -> Layer:
        return self.position.layer

    @property
    def battery(self) -> int:
        return self._battery

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def energy(self) -> EnergySettings | None:
        return self._energy

    @property
    def is_low(self) -> bool:
        return self.energy is not None and self.battery < self.energy.low_threshold

    @property
    def state(self) -> RobotState:
        return self._state

    @abstractmethod
    def can_enter(self, kind: CellKind) -> bool:
        """Return whether the robot can traverse the given terrain."""

    @abstractmethod
    def can_service(
        self, kind: Literal["parcel", "scan"], load: Literal["small", "large"] | None
    ) -> bool:
        """Return whether the robot supports the work kind and load."""

    def dispatch_preference(self) -> int:
        """Return a tie-break rank, where lower values are preferred."""
        return 0

    def transition(self, state: RobotState) -> None:
        if not isinstance(state, RobotState):
            raise TypeError("state must be a RobotState")
        if state is RobotState.FAULTED and self.state is state:
            return
        if state not in _TRANSITIONS[self.state]:
            raise ValueError(f"cannot transition from {self.state.value} to {state.value}")
        if self.state is RobotState.CHARGING and state is RobotState.IDLE:
            if self.battery < self._capacity:
                raise ValueError("charging must reach capacity before returning to idle")
        self._state = state

    def validate_move(self, target: Location, *, energy_cost: int) -> None:
        """Check local movement preconditions without changing state."""
        if self.state not in (RobotState.WORKING, RobotState.TO_CHARGE):
            raise ValueError(f"cannot move while {self.state.value}")
        if not isinstance(target, Location):
            raise TypeError("move target must be a Location")
        distance = abs(target.row - self.location.row) + abs(target.column - self.location.column)
        if distance != 1:
            raise ValueError("move target must be one orthogonal step away")
        if type(energy_cost) is not int or not 0 < energy_cost <= self.battery:
            raise ValueError("move cost must be a positive integer within available battery")
        if self.energy is not None and energy_cost != self.energy.move_cost:
            raise ValueError("move cost must match the robot's energy settings")

    def commit_move(self, target: Location, *, energy_cost: int) -> None:
        """Apply an already authorised step and its energy debit."""
        self.validate_move(target, energy_cost=energy_cost)
        self._position = Position(target, self.layer)
        self._battery -= energy_cost

    def accept_charge(self, amount: int) -> None:
        if self.state is not RobotState.CHARGING:
            raise ValueError("robot must be charging to accept charge")
        if type(amount) is not int or amount <= 0:
            raise ValueError("charge amount must be a positive integer")
        self._battery = min(self._capacity, self.battery + amount)


class PickerRobot(Robot):
    START_LAYER: ClassVar[Layer] = Layer.GROUND

    @staticmethod
    def can_enter(kind: CellKind) -> bool:
        return kind in (CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.DOCK)

    def can_service(
        self, kind: Literal["parcel", "scan"], load: Literal["small", "large"] | None
    ) -> bool:
        return kind == "parcel" and load == "small"


class PriorityPickerRobot(PickerRobot):
    """A picker with priority over standard pickers at equal route distance."""

    def dispatch_preference(self) -> int:
        return -1


class HeavyForklift(Robot):
    START_LAYER: ClassVar[Layer] = Layer.GROUND

    @staticmethod
    def can_enter(kind: CellKind) -> bool:
        return kind in (CellKind.FLOOR, CellKind.DOCK)

    def can_service(
        self, kind: Literal["parcel", "scan"], load: Literal["small", "large"] | None
    ) -> bool:
        return kind == "parcel" and load == "large"


class DroneScanner(Robot):
    START_LAYER: ClassVar[Layer] = Layer.AIR

    @staticmethod
    def can_enter(kind: CellKind) -> bool:
        return isinstance(kind, CellKind)

    def can_service(
        self, kind: Literal["parcel", "scan"], load: Literal["small", "large"] | None
    ) -> bool:
        return kind == "scan" and load is None


def can_enter(
    warehouse: Warehouse, robot: Robot, location: Location, *, dock_goal: Location | None
) -> bool:
    """Check static entry eligibility with an optional permitted dock endpoint."""
    kind = warehouse.cells.get(location)
    return (
        kind is not None
        and robot.can_enter(kind)
        and (kind is not CellKind.DOCK or location == dock_goal)
    )
