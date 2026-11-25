import unittest
from fractions import Fraction

from warehouse_fleet.domain.grid import Location
from warehouse_fleet.domain.orders import Assignment, Order, OrderKind, OrderRecord, OrderStatus
from warehouse_fleet.engine.metrics import RunMetrics


def delivered(order_id, carrier, queued, completed, generation=1):
    cell = Location(0, 0)
    order = Order(order_id, OrderKind.PARCEL, cell, cell, "small")
    return OrderRecord(order, OrderStatus.COMPLETED, None, queued,
                       Assignment(order_id, carrier, generation), completion_tick=completed)


class MetricsTests(unittest.TestCase):
    def test_average_uses_integer_tick_deltas_and_final_carrier_type(self):
        orders = (
            delivered("reassigned", "priority", 2, 5, generation=2),
            delivered("second", "priority", 4, 6),
            delivered("third", "picker", 1, 9),
        )
        summary = RunMetrics().summary(
            orders, {"priority": "priority_picker", "picker": "picker", "drone": "drone_scanner"}, 0
        )
        self.assertEqual(summary.delivered_orders, 3)
        self.assertEqual(summary.average_delivery_ticks_by_type, (
            ("drone_scanner", None), ("picker", Fraction(8)), ("priority_picker", Fraction(5, 2)),
        ))

    def test_average_keeps_exact_nonterminating_fraction(self):
        orders = tuple(delivered(str(tick), "P", 0, tick) for tick in (2, 3, 5))
        summary = RunMetrics().summary(orders, {"P": "picker"}, 0)
        self.assertEqual(summary.average_delivery_ticks_by_type, (("picker", Fraction(10, 3)),))
