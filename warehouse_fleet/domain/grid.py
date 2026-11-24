"""Immutable coordinates, layered positions and warehouse terrain."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType


class CellKind(Enum):
    FLOOR = "floor"
    SHELF = "shelf"
    DOCK = "dock"
    NARROW_AISLE = "narrow_aisle"
    BLOCKED = "blocked"


class Layer(Enum):
    GROUND = "ground"
    AIR = "air"


@dataclass(frozen=True, slots=True)
class Location:
    row: int
    column: int

    def __post_init__(self) -> None:
        if type(self.row) is not int or type(self.column) is not int:
            raise TypeError("row and column must be integers")
        if self.row < 0 or self.column < 0:
            raise ValueError("row and column must be nonnegative")


@dataclass(frozen=True, slots=True)
class Position:
    location: Location
    layer: Layer

    def __post_init__(self) -> None:
        if not isinstance(self.location, Location) or not isinstance(self.layer, Layer):
            raise TypeError("position requires a Location and a Layer")


class Warehouse:
    """A rectangular grid with fixed north, east, south, west neighbour order."""

    def __init__(self, grid: Sequence[Sequence[CellKind]]) -> None:
        if not grid or not grid[0]:
            raise ValueError("warehouse grid must have at least one row and column")
        width = len(grid[0])
        cells: dict[Location, CellKind] = {}
        for row_index, row in enumerate(grid):
            if len(row) != width:
                raise ValueError(f"grid row {row_index} must have {width} cells")
            for column, kind in enumerate(row):
                location = Location(row_index, column)
                if not isinstance(kind, CellKind):
                    raise TypeError(f"grid cell {location} must be a CellKind")
                cells[location] = kind
        self._rows = len(grid)
        self._columns = width
        self._cells = MappingProxyType(cells)

    @property
    def rows(self) -> int:
        return self._rows

    @property
    def columns(self) -> int:
        return self._columns

    @property
    def cells(self) -> Mapping[Location, CellKind]:
        return self._cells

    def kind_at(self, location: Location) -> CellKind:
        if not isinstance(location, Location):
            raise TypeError("expected a Location")
        if location not in self._cells:
            raise ValueError(f"{location} is outside the warehouse grid")
        return self._cells[location]

    def neighbours(self, location: Location) -> tuple[Location, ...]:
        """Return in-bounds adjacent cells regardless of terrain."""
        self.kind_at(location)
        coordinates = (
            (location.row - 1, location.column),
            (location.row, location.column + 1),
            (location.row + 1, location.column),
            (location.row, location.column - 1),
        )
        return tuple(
            Location(row, column)
            for row, column in coordinates
            if 0 <= row < self.rows and 0 <= column < self.columns
        )
