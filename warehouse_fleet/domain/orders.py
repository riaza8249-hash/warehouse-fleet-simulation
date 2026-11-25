"""Order specifications, assignment identity and authoritative cargo custody."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Literal

from .grid import CellKind, Location, Warehouse
from .robots import Robot, RobotState, can_enter


class OrderKind(Enum):
    PARCEL = "parcel"
    SCAN = "scan"


class OrderStatus(Enum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class Order:
    id: str
    kind: OrderKind
    source: Location
    destination: Location | None = None
    load: Literal["small", "large"] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("order ID must be a nonblank string")
        if not isinstance(self.kind, OrderKind) or not isinstance(self.source, Location):
            raise TypeError("order requires an OrderKind and a source Location")
        if self.kind is OrderKind.PARCEL:
            if not isinstance(self.destination, Location) or self.load not in ("small", "large"):
                raise ValueError("parcel requires a destination Location and a small or large load")
        elif self.destination is not None or self.load is not None:
            raise ValueError("scan requires only a target Location")

    def can_be_serviced_by(self, robot: Robot) -> bool:
        kind = "parcel" if self.kind is OrderKind.PARCEL else "scan"
        return robot.can_service(kind, self.load)


@dataclass(frozen=True, slots=True)
class Assignment:
    order_id: str
    robot_id: str
    generation: int


@dataclass(frozen=True, slots=True)
class OrderRecord:
    """Snapshot retaining the latest assignment token to recognise repeated releases."""

    order: Order
    status: OrderStatus
    cargo_location: Location | None
    first_queue_tick: int
    assignment: Assignment | None = None
    cargo_dropped: bool = False
    completion_tick: int | None = None

    @property
    def assignee_id(self) -> str | None:
        if self.status is OrderStatus.PENDING or self.assignment is None:
            return None
        return self.assignment.robot_id


def _service_cells(warehouse: Warehouse, kind: OrderKind, endpoint: Location) -> tuple[Location, ...]:
    terrain = warehouse.cells.get(endpoint)
    if terrain is None:
        return ()
    if terrain is CellKind.DOCK or (terrain is CellKind.SHELF and kind is OrderKind.PARCEL):
        return warehouse.neighbours(endpoint)
    return (endpoint,)


def validate_endpoint(warehouse: Warehouse, kind: OrderKind, endpoint: Location) -> None:
    """Validate static terrain before dispatch considers individual robot capabilities."""
    allowed = (
        (CellKind.FLOOR, CellKind.NARROW_AISLE)
        if kind is OrderKind.PARCEL
        else (CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.SHELF, CellKind.BLOCKED)
    )
    if not any(warehouse.kind_at(cell) in allowed for cell in _service_cells(warehouse, kind, endpoint)):
        raise ValueError(f"{kind.value} endpoint {endpoint} has no legal service cell")


def service_locations(
    warehouse: Warehouse, robot: Robot, order: Order, endpoint: Location, *, dropped: bool = False
) -> tuple[Location, ...]:
    """Return legal service positions in warehouse neighbour order.

    A dropped parcel requires entry onto its actual cell. A robot already
    standing on a dock may collect cargo dropped there.
    """
    cells = (endpoint,) if dropped else _service_cells(warehouse, order.kind, endpoint)
    dock_goal = robot.location if dropped else None
    return tuple(cell for cell in cells if can_enter(warehouse, robot, cell, dock_goal=dock_goal))


class OrderQueue:
    """Own FIFO pending order and immutable lifecycle snapshots."""

    def __init__(self, warehouse: Warehouse, orders: Iterable[Order], *, tick: int = 0) -> None:
        if type(tick) is not int or tick < 0:
            raise ValueError("initial queue tick must be a nonnegative integer")
        self._warehouse = warehouse
        self._latest_tick = tick
        # Dictionary insertion order gives FIFO iteration and keyed removal.
        self._pending: dict[str, None] = {}
        self._records: dict[str, OrderRecord] = {}
        self._active: dict[str, str] = {}
        self._last_service_tick: dict[str, int] = {}
        for order in orders:
            if order.id in self._records:
                raise ValueError(f"duplicate order ID {order.id!r}")
            validate_endpoint(warehouse, order.kind, order.source)
            if order.destination is not None:
                validate_endpoint(warehouse, order.kind, order.destination)
            cargo = order.source if order.kind is OrderKind.PARCEL else None
            self._records[order.id] = OrderRecord(order, OrderStatus.PENDING, cargo, tick)
            self._pending[order.id] = None

    @property
    def warehouse(self) -> Warehouse:
        return self._warehouse

    @property
    def latest_tick(self) -> int:
        return self._latest_tick

    def record(self, order_id: str) -> OrderRecord:
        return self._records[order_id]

    def records_snapshot(self) -> tuple[OrderRecord, ...]:
        """Return every order in its original scenario order."""
        return tuple(self._records.values())

    def pending_snapshot(self) -> tuple[OrderRecord, ...]:
        return tuple(self._records[order_id] for order_id in self._pending)

    def active_for(self, robot_id: str) -> OrderRecord | None:
        order_id = self._active.get(robot_id)
        return None if order_id is None else self._records[order_id]

    def _check_tick(self, tick: int) -> None:
        if type(tick) is not int or tick < self._latest_tick:
            raise ValueError("order event tick must be an integer at or after the latest queue update")

    def assign(self, order_id: str, robot: Robot, *, tick: int) -> Assignment:
        record = self.record(order_id)
        self._check_tick(tick)
        if record.status is not OrderStatus.PENDING:
            raise ValueError(f"order {order_id!r} is not pending")
        if robot.state is not RobotState.IDLE or robot.id in self._active:
            raise ValueError(f"robot {robot.id!r} is unavailable")
        if not record.order.can_be_serviced_by(robot):
            raise ValueError(f"robot {robot.id!r} cannot service order {order_id!r}")
        generation = 1 if record.assignment is None else record.assignment.generation + 1
        assignment = Assignment(order_id, robot.id, generation)
        self._records[order_id] = replace(
            record, status=OrderStatus.ASSIGNED, assignment=assignment
        )
        del self._pending[order_id]
        self._active[robot.id] = order_id
        self._latest_tick = tick
        return assignment

    def _assigned_record(self, assignment: Assignment, robot: Robot) -> OrderRecord:
        record = self.record(assignment.order_id)
        if assignment != record.assignment or robot.id != assignment.robot_id:
            raise ValueError(f"stale or foreign assignment for order {record.order.id!r}")
        return record

    def _check_service(
        self, record: OrderRecord, robot: Robot, tick: int, endpoint: Location, *, dropped: bool = False
    ) -> None:
        self._check_tick(tick)
        if robot.state is not RobotState.WORKING:
            raise ValueError(f"robot {robot.id!r} must be working to service an order")
        if tick <= self._last_service_tick.get(robot.id, -1):
            raise ValueError(f"robot {robot.id!r} has already serviced an order at this tick or later")
        if robot.location not in service_locations(self._warehouse, robot, record.order, endpoint,
                                                   dropped=dropped):
            raise ValueError(f"robot {robot.id!r} is outside the legal service positions")

    def pickup(self, assignment: Assignment, robot: Robot, *, tick: int) -> OrderRecord:
        record = self._assigned_record(assignment, robot)
        if record.status is not OrderStatus.ASSIGNED or record.cargo_location is None:
            raise ValueError("pickup requires an assigned parcel awaiting collection")
        self._check_service(record, robot, tick, record.cargo_location, dropped=record.cargo_dropped)
        updated = replace(record, status=OrderStatus.IN_PROGRESS, cargo_location=None,
                          cargo_dropped=False)
        self._records[record.order.id] = updated
        self._last_service_tick[robot.id] = tick
        self._latest_tick = tick
        return updated

    def complete(self, assignment: Assignment, robot: Robot, *, tick: int) -> OrderRecord:
        record = self._assigned_record(assignment, robot)
        order = record.order
        if order.kind is OrderKind.PARCEL:
            if record.status is not OrderStatus.IN_PROGRESS or order.destination is None:
                raise ValueError("delivery requires an in-progress parcel in custody")
            endpoint = order.destination
        else:
            if record.status is not OrderStatus.ASSIGNED:
                raise ValueError("scan completion requires an assigned scan")
            endpoint = order.source
        self._check_service(record, robot, tick, endpoint)
        updated = replace(record, status=OrderStatus.COMPLETED, completion_tick=tick)
        self._records[order.id] = updated
        self._last_service_tick[robot.id] = tick
        del self._active[robot.id]
        self._latest_tick = tick
        return updated

    def release(self, assignment: Assignment, robot: Robot, *, tick: int) -> bool:
        """Requeue unfinished work once, dropping any carried parcel at the current cell."""
        record = self._assigned_record(assignment, robot)
        if record.status is OrderStatus.PENDING:
            return False
        if record.status is OrderStatus.COMPLETED:
            raise ValueError("completed orders cannot be released")
        self._check_tick(tick)
        carrying = record.status is OrderStatus.IN_PROGRESS
        cargo = robot.location if carrying else record.cargo_location
        if carrying and not can_enter(self._warehouse, robot, robot.location, dock_goal=robot.location):
            raise ValueError("cannot drop cargo outside the robot's legal terrain")
        self._records[record.order.id] = replace(
            record, status=OrderStatus.PENDING, cargo_location=cargo,
            cargo_dropped=carrying or record.cargo_dropped,
        )
        del self._active[robot.id]
        self._pending[record.order.id] = None
        self._latest_tick = tick
        return True
