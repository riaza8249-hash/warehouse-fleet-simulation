"""Collect ordered domain events for a single simulation tick."""

from dataclasses import dataclass

from ..domain.grid import Location
from ..domain.orders import OrderRecord

EventValue = str | int | None | tuple[int, int] | tuple[str, ...] | tuple[tuple[str, ...], ...]


def coordinates(location: Location) -> tuple[int, int]:
    return location.row, location.column


@dataclass(frozen=True, slots=True)
class Event:
    tick: int
    phase: int
    sequence: int
    event_type: str
    details: tuple[tuple[str, EventValue], ...]


class EventLog:
    def __init__(self, tick: int) -> None:
        self._tick = tick
        self._events: list[Event] = []

    def emit(self, phase: int, event_type: str, **details: EventValue) -> None:
        self._events.append(Event(
            self._tick, phase, len(self._events) + 1, event_type, tuple(details.items())
        ))

    def record_release(self, phase: int, record: OrderRecord, reason: str) -> None:
        assignment = record.assignment
        assert assignment is not None
        cargo = None if record.cargo_location is None else coordinates(record.cargo_location)
        self.emit(phase, "order_released", robot_id=assignment.robot_id, order_id=record.order.id,
                  generation=assignment.generation, cargo_location=cargo, reason=reason)

    def snapshot(self) -> tuple[Event, ...]:
        return tuple(self._events)
