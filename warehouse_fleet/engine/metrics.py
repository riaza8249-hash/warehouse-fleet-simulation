"""Accumulate fault events and summarize authoritative run outcomes."""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from ..domain.orders import OrderKind, OrderRecord, OrderStatus
from .events import Event


@dataclass(frozen=True, slots=True)
class RunSummary:
    delivered_orders: int
    faults: int
    deadlocks_resolved: int
    average_delivery_ticks_by_type: tuple[tuple[str, Fraction | None], ...]
    scans_completed: int
    pending_orders: int
    assigned_orders: int


class RunMetrics:
    def __init__(self) -> None:
        self._faults = 0

    def record_tick(self, events: tuple[Event, ...]) -> None:
        """Count fault occurrences from the newly committed tick."""
        self._faults += sum(event.event_type == "fault" for event in events)

    def summary(
        self, orders: tuple[OrderRecord, ...], robot_types: Mapping[str, str],
        deadlocks_resolved: int,
    ) -> RunSummary:
        totals = dict.fromkeys(sorted(set(robot_types.values())), 0)
        counts = dict.fromkeys(totals, 0)
        scans = pending = assigned = 0
        for record in orders:
            if record.status is OrderStatus.PENDING:
                pending += 1
            elif record.status is not OrderStatus.COMPLETED:
                assigned += 1
            elif record.order.kind is OrderKind.SCAN:
                scans += 1
            else:
                assert record.assignee_id is not None and record.completion_tick is not None
                robot_type = robot_types[record.assignee_id]
                totals[robot_type] += record.completion_tick - record.first_queue_tick
                counts[robot_type] += 1
        averages = tuple(
            (robot_type, Fraction(total, counts[robot_type]) if counts[robot_type] else None)
            for robot_type, total in totals.items()
        )
        return RunSummary(sum(counts.values()), self._faults, deadlocks_resolved, averages,
                          scans, pending, assigned)
