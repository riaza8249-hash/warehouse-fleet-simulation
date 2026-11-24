"""Read and validate scenario JSON at the package boundary."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from .domain.grid import CellKind, Location, Position, Warehouse
from .domain.orders import Order, OrderKind, validate_endpoint
from .domain.robots import (
    DroneScanner, EnergySettings, HeavyForklift, PickerRobot, PriorityPickerRobot, Robot,
)
from .engine.faults import FaultSettings

Coordinate = tuple[int, int]
RobotType = Literal["picker", "heavy_forklift", "drone_scanner", "priority_picker"]
LoadSize = Literal["small", "large"]
TERRAIN = ("floor", "shelf", "dock", "narrow_aisle", "blocked")
_ROBOT_CLASSES = {
    "picker": PickerRobot,
    "heavy_forklift": HeavyForklift,
    "drone_scanner": DroneScanner,
    "priority_picker": PriorityPickerRobot,
}


class ScenarioError(ValueError):
    """A scenario file could not be read or failed validation."""


@dataclass(frozen=True, slots=True)
class RobotSpec:
    id: str
    type: RobotType
    start: Coordinate
    energy: EnergySettings | None = None


@dataclass(frozen=True, slots=True)
class ParcelSpec:
    id: str
    source: Coordinate
    destination: Coordinate
    load: LoadSize


@dataclass(frozen=True, slots=True)
class ScanSpec:
    id: str
    target: Coordinate


@dataclass(frozen=True, slots=True)
class Scenario:
    grid: tuple[tuple[str, ...], ...]
    robots: tuple[RobotSpec, ...]
    orders: tuple[ParcelSpec | ScanSpec, ...]
    max_ticks: int
    faults: FaultSettings | None = None

    def to_warehouse(self) -> Warehouse:
        """Construct the terrain domain model from the validated grid."""
        return Warehouse(tuple(tuple(CellKind(cell) for cell in row) for row in self.grid))

    def to_orders(self) -> tuple[Order, ...]:
        """Construct domain orders in the input FIFO sequence."""
        return tuple(
            Order(spec.id, OrderKind.PARCEL, Location(*spec.source),
                  Location(*spec.destination), spec.load)
            if isinstance(spec, ParcelSpec)
            else Order(spec.id, OrderKind.SCAN, Location(*spec.target))
            for spec in self.orders
        )

    def to_fleet(
        self, *, capacity: int | None = None, battery: int | None = None
    ) -> tuple[Robot, ...]:
        """Construct configured robots, with explicit M5 fixture values as a fallback."""
        fleet: list[Robot] = []
        for spec in self.robots:
            robot_class = _ROBOT_CLASSES[spec.type]
            position = Position(Location(*spec.start), robot_class.START_LAYER)
            if spec.energy is not None:
                fleet.append(robot_class(spec.id, position, energy=spec.energy))
            elif capacity is not None and battery is not None:
                fleet.append(robot_class(spec.id, position, capacity=capacity, battery=battery))
            else:
                raise ScenarioError(f"robot {spec.id!r} requires energy settings")
        return tuple(fleet)


def _fields(
    value: object, path: str, *required: str, optional: tuple[str, ...] = ()
) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ScenarioError(f"{path}: expected an object")
    for field in required:
        if field not in value:
            raise ScenarioError(f"{path}.{field}: required field is missing")
    for field in value:
        if field not in required and field not in optional:
            raise ScenarioError(f"{path}.{field}: unknown field")
    return value


def _energy_settings(value: object, path: str) -> EnergySettings:
    fields = _fields(value, path, "capacity", "starting_energy", "move_cost", "low_threshold",
                     "charge_rate")
    integers: dict[str, int] = {}
    for key, item in fields.items():
        if type(item) is not int:
            raise ScenarioError(f"{path}.{key}: expected an integer")
        integers[key] = item
    try:
        return EnergySettings(**integers)
    except ValueError as error:
        raise ScenarioError(f"{path}.{error}") from error


def _fault_settings(value: object) -> FaultSettings:
    path = "$.faults"
    fields = _fields(value, path, "probability", "repair_duration")
    probability = fields["probability"]
    duration = fields["repair_duration"]
    if type(probability) not in (int, float):
        raise ScenarioError(f"{path}.probability: expected a number")
    if type(duration) is not int:
        raise ScenarioError(f"{path}.repair_duration: expected an integer")
    try:
        return FaultSettings(probability, duration)
    except ValueError as error:
        raise ScenarioError(f"{path}.{error}") from error


def _array(value: object, path: str) -> list[object]:
    if not isinstance(value, list):
        raise ScenarioError(f"{path}: expected an array")
    return value


def _unique_id(value: object, path: str, seen: set[str]) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ScenarioError(f"{path}: expected a nonblank string")
    if value in seen:
        raise ScenarioError(f"{path}: duplicate ID {value!r}")
    seen.add(value)
    return value


def _coordinate(value: object, path: str, rows: int, columns: int) -> Coordinate:
    parts = _array(value, path)
    if len(parts) != 2:
        raise ScenarioError(f"{path}: expected a [row, column] pair")
    row, column = parts
    if type(row) is not int or type(column) is not int:
        raise ScenarioError(f"{path}: row and column must be integers")
    if not (0 <= row < rows and 0 <= column < columns):
        raise ScenarioError(f"{path}: expected row in 0..{rows - 1} "
                            f"and column in 0..{columns - 1}")
    return row, column


def _grid(value: object) -> tuple[tuple[str, ...], ...]:
    rows = _array(value, "$.grid")
    if not rows:
        raise ScenarioError("$.grid: expected at least one row")
    width = len(_array(rows[0], "$.grid[0]"))
    if width == 0:
        raise ScenarioError("$.grid[0]: expected at least one terrain cell")
    grid: list[tuple[str, ...]] = []
    for index, row in enumerate(rows):
        path = f"$.grid[{index}]"
        cells = _array(row, path)
        if len(cells) != width:
            raise ScenarioError(f"{path}: expected {width} terrain cells")
        validated: list[str] = []
        for column, cell in enumerate(cells):
            if not isinstance(cell, str) or cell not in TERRAIN:
                raise ScenarioError(f"{path}[{column}]: expected one of {', '.join(TERRAIN)}")
            validated.append(cell)
        grid.append(tuple(validated))
    return tuple(grid)


def _validate_starting_poses(scenario: Scenario, warehouse: Warehouse) -> None:
    occupied: dict[Position, str] = {}
    occupied_docks: dict[Location, str] = {}
    for index, robot in enumerate(scenario.robots):
        robot_class = _ROBOT_CLASSES[robot.type]
        location = Location(*robot.start)
        position = Position(location, robot_class.START_LAYER)
        terrain = warehouse.kind_at(location)
        path = f"$.robots[{index}].start"
        if not robot_class.can_enter(terrain):
            raise ScenarioError(f"{path}: {robot.type} cannot start on {terrain.value}")
        if terrain is CellKind.DOCK and location in occupied_docks:
            raise ScenarioError(f"{path}: dock already occupied by {occupied_docks[location]!r}")
        if position in occupied:
            raise ScenarioError(
                f"{path}: {position.layer.value} position already occupied by {occupied[position]!r}"
            )
        occupied[position] = robot.id
        if terrain is CellKind.DOCK:
            occupied_docks[location] = robot.id


def _parse(value: object) -> Scenario:
    fields = _fields(value, "$", "grid", "robots", "orders", "max_ticks", optional=("faults",))
    grid = _grid(fields["grid"])
    rows, columns = len(grid), len(grid[0])
    max_ticks = fields["max_ticks"]
    if type(max_ticks) is not int or max_ticks <= 0:
        raise ScenarioError("$.max_ticks: expected a positive integer")
    faults = _fault_settings(fields["faults"]) if "faults" in fields else None

    robot_records = _array(fields["robots"], "$.robots")
    if not robot_records:
        raise ScenarioError("$.robots: expected at least one robot")
    robots: list[RobotSpec] = []
    robot_ids: set[str] = set()
    for index, record in enumerate(robot_records):
        path = f"$.robots[{index}]"
        robot = _fields(record, path, "id", "type", "start", optional=("energy",))
        robot_id = _unique_id(robot["id"], f"{path}.id", robot_ids)
        robot_type = robot["type"]
        if not isinstance(robot_type, str) or robot_type not in _ROBOT_CLASSES:
            raise ScenarioError(f"{path}.type: expected one of {', '.join(_ROBOT_CLASSES)}")
        start = _coordinate(robot["start"], f"{path}.start", rows, columns)
        energy = _energy_settings(robot["energy"], f"{path}.energy") if "energy" in robot else None
        robots.append(RobotSpec(robot_id, cast(RobotType, robot_type), start, energy))

    orders: list[ParcelSpec | ScanSpec] = []
    order_ids: set[str] = set()
    for index, record in enumerate(_array(fields["orders"], "$.orders")):
        path = f"$.orders[{index}]"
        if not isinstance(record, dict):
            raise ScenarioError(f"{path}: expected an object")
        kind = record.get("kind")
        if "kind" not in record:
            raise ScenarioError(f"{path}.kind: required field is missing")
        if kind == "parcel":
            parcel = _fields(record, path, "id", "kind", "source", "destination", "load")
            order_id = _unique_id(parcel["id"], f"{path}.id", order_ids)
            source = _coordinate(parcel["source"], f"{path}.source", rows, columns)
            destination = _coordinate(parcel["destination"], f"{path}.destination", rows, columns)
            load = parcel["load"]
            if load not in ("small", "large"):
                raise ScenarioError(f"{path}.load: expected small or large")
            orders.append(ParcelSpec(order_id, source, destination, cast(LoadSize, load)))
        elif kind == "scan":
            scan = _fields(record, path, "id", "kind", "target")
            order_id = _unique_id(scan["id"], f"{path}.id", order_ids)
            target = _coordinate(scan["target"], f"{path}.target", rows, columns)
            orders.append(ScanSpec(order_id, target))
        else:
            raise ScenarioError(f"{path}.kind: expected parcel or scan")
    scenario = Scenario(grid, tuple(robots), tuple(orders), max_ticks, faults)
    warehouse = scenario.to_warehouse()
    _validate_starting_poses(scenario, warehouse)
    for index, order in enumerate(scenario.to_orders()):
        path = f"$.orders[{index}]"
        if order.kind is OrderKind.SCAN:
            endpoints = (("target", order.source),)
        else:
            endpoints = (("source", order.source), ("destination", order.destination))
        for field, endpoint in endpoints:
            if endpoint is not None:
                try:
                    validate_endpoint(warehouse, order.kind, endpoint)
                except ValueError as error:
                    raise ScenarioError(f"{path}.{field}: {error}") from error
    return scenario


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ScenarioError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def load_scenario(path: str | Path) -> Scenario:
    """Load a UTF-8 scenario file and return immutable validated data."""
    source = Path(path)
    try:
        value = json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
        return _parse(value)
    except json.JSONDecodeError as error:
        raise ScenarioError(
            f"{source}: invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise ScenarioError(f"{source}: {error}") from error
