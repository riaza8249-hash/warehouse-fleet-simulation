import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

from warehouse_fleet.domain.grid import Layer, Location, Position
from warehouse_fleet.domain.orders import OrderStatus
from warehouse_fleet.domain.robots import RobotState
from warehouse_fleet.engine.faults import FaultEvent, FaultSettings
from warehouse_fleet.engine.simulation import Simulation, StopReason
from warehouse_fleet.scenario import ScenarioError, load_scenario

BASELINE = Path(__file__).resolve().parents[1] / "scenarios" / "baseline.json"
ENERGY = {"capacity": 20, "starting_energy": 20, "move_cost": 1, "low_threshold": 5, "charge_rate": 4}


def robot_spec(robot_id, row, column, *, battery=20, kind="picker"):
    return {"id": robot_id, "type": kind, "start": [row, column],
            "energy": dict(ENERGY, starting_energy=battery)}


def parcel_spec(order_id, source, destination):
    return {"id": order_id, "kind": "parcel", "source": source, "destination": destination,
            "load": "small"}


class SimulationTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return load_scenario(path)

    def test_initial_snapshot_is_immutable_and_uses_stable_orders(self):
        simulation = Simulation(load_scenario(BASELINE), seed=0)
        initial = simulation.snapshot()
        self.assertEqual((simulation.tick, simulation.stop_reason), (0, None))
        self.assertEqual((simulation.warehouse.rows, simulation.warehouse.columns), (3, 4))
        self.assertEqual([robot.id for robot in initial.robots], ["D1", "F1", "P1"])
        self.assertEqual(initial.robots[0].position, Position(Location(0, 0), Layer.AIR))
        self.assertEqual(initial.pending_order_ids, ("O1", "O2", "O3"))
        self.assertEqual([record.order.id for record in initial.orders], ["O1", "O2", "O3"])
        self.assertEqual(initial.dock_claims, ())
        self.assertIsNone(initial.last_step)
        with self.assertRaises(FrozenInstanceError):
            initial.robots[0].battery = 0
        first = simulation.step()
        self.assertEqual((initial.tick, first.tick), (0, 1))
        self.assertEqual(initial.orders[0].status, OrderStatus.PENDING)
        self.assertEqual(first.orders[0].status, OrderStatus.IN_PROGRESS)

    def test_run_continues_from_a_step_and_completion_at_cap_takes_precedence(self):
        scenario = replace(load_scenario(BASELINE), max_ticks=4)
        simulation = Simulation(scenario, seed=0)
        self.assertEqual(simulation.step().tick, 1)
        final = simulation.run()
        self.assertEqual((final.tick, final.stop_reason), (4, StopReason.ALL_ORDERS_COMPLETE))
        self.assertEqual([record.completion_tick for record in final.orders], [3, 4, 2])
        self.assertEqual([record.assignee_id for record in final.orders], ["P1", "F1", "D1"])
        self.assertTrue(all(record.status is OrderStatus.COMPLETED for record in final.orders))
        self.assertEqual(final.pending_order_ids, ())
        self.assertEqual(simulation.step(), final)
        summary = simulation.summary()
        self.assertEqual((summary.delivered_orders, summary.scans_completed), (2, 1))
        self.assertEqual(summary.average_delivery_ticks_by_type,
                         (("drone_scanner", None), ("heavy_forklift", 4), ("picker", 3)))
        self.assertEqual(simulation.run(), final)
        self.assertEqual(simulation.summary(), summary)

    def test_empty_orders_stop_at_tick_zero_before_fault_checks(self):
        scenario = replace(load_scenario(BASELINE), orders=(), faults=FaultSettings(1, 2))
        simulation = Simulation(scenario, seed=0)
        final = simulation.run()
        self.assertEqual((final.tick, final.stop_reason), (0, StopReason.ALL_ORDERS_COMPLETE))
        self.assertEqual(final.orders, ())
        self.assertIsNone(final.last_step)
        self.assertTrue(all(robot.state is RobotState.IDLE for robot in final.robots))
        self.assertEqual(simulation.step(), final)
        summary = simulation.summary()
        self.assertEqual((summary.delivered_orders, summary.faults, summary.deadlocks_resolved), (0, 0, 0))
        self.assertTrue(all(mean is None for _, mean in summary.average_delivery_ticks_by_type))

    def test_unreachable_work_waits_until_tick_limit_without_inventing_progress(self):
        scenario = self.load({
            "grid": [["floor", "blocked", "floor", "dock"]],
            "robots": [robot_spec("P", 0, 0)],
            "orders": [parcel_spec("O", [0, 0], [0, 2])],
            "max_ticks": 3,
        })
        simulation = Simulation(scenario, seed=0)
        self.assertIsNone(simulation.step().stop_reason)
        final = simulation.run()
        self.assertEqual((final.tick, final.stop_reason), (3, StopReason.TICK_LIMIT))
        self.assertEqual(final.pending_order_ids, ("O",))
        self.assertEqual(final.orders[0].status, OrderStatus.PENDING)
        self.assertEqual(final.orders[0].cargo_location, Location(0, 0))
        self.assertIsNone(final.orders[0].completion_tick)
        self.assertEqual((final.robots[0].position.location, final.robots[0].battery), (Location(0, 0), 20))
        self.assertEqual((final.last_step.moves, final.last_step.services), ((), ()))
        self.assertEqual(final.unresolved_deadlocks, ())
        summary = simulation.summary()
        self.assertEqual((summary.delivered_orders, summary.pending_orders, summary.assigned_orders), (0, 1, 0))
        self.assertEqual(simulation.run(), final)

    def charging_scenario(self):
        return self.load({
            "grid": [["dock", "floor"]],
            "robots": [robot_spec("P", 0, 0, battery=4)],
            "orders": [parcel_spec("O", [0, 1], [0, 1])],
            "max_ticks": 5,
            "faults": {"probability": 0.5, "repair_duration": 2},
        })

    def test_fault_precedes_charging_and_repair_restores_dock_eligibility(self):
        simulation = Simulation(self.charging_scenario(), seed=37)
        self.assertIs(simulation.snapshot().robots[0].state, RobotState.NEEDS_DOCK)
        step1, step2, step3, step4, step5 = (simulation.step() for _ in range(5))
        self.assertEqual(step1.dock_claims, ((Location(0, 0), "P"),))
        self.assertEqual(step2.last_step.faults, (FaultEvent("P", 4),))
        self.assertEqual(step2.dock_claims, ())
        self.assertEqual((step2.robots[0].state, step2.robots[0].battery), (RobotState.FAULTED, 4))
        self.assertEqual(step3.robots, step2.robots)
        self.assertEqual(step4.last_step.repaired, ("P",))
        self.assertEqual(step4.dock_claims, step1.dock_claims)
        self.assertEqual((step4.robots[0].state, step4.robots[0].battery), (RobotState.CHARGING, 4))
        self.assertEqual(step5.robots[0].battery, 8)
        self.assertEqual(step5.stop_reason, StopReason.TICK_LIMIT)
        self.assertEqual(simulation.summary().faults, 1)
        simulation.step()
        simulation.run()
        self.assertEqual(simulation.summary().faults, 1)

    def test_same_seed_replays_complete_snapshot_progression(self):
        scenario = self.charging_scenario()

        def trace(seed):
            simulation = Simulation(scenario, seed=seed)
            states = [simulation.snapshot()]
            while simulation.stop_reason is None:
                states.append(simulation.step())
            return states

        first = trace(37)
        self.assertEqual(first, trace(37))
        self.assertNotEqual(first, trace(1))
        self.assertTrue(any(state.last_step and state.last_step.faults for state in first))

    def test_resolvable_deadlock_retains_custody_and_finishes_once(self):
        scenario = self.load({
            "grid": [
                ["floor"] * 5,
                ["blocked", "floor", "blocked", "blocked", "dock"],
            ],
            "robots": [robot_spec("B", 0, 2), robot_spec("A", 0, 1)],
            "orders": [parcel_spec("east", [0, 1], [0, 3]), parcel_spec("west", [0, 2], [0, 0])],
            "max_ticks": 12,
        })
        simulation = Simulation(scenario, seed=0)
        events = []
        completed = []
        while simulation.stop_reason is None:
            state = simulation.step()
            events.extend(event.kind for event in state.last_step.deadlocks)
            completed.extend(record.order.id for record in state.last_step.services
                             if record.status is OrderStatus.COMPLETED)
        self.assertEqual(events, ["detected", "yield_started", "resolved"])
        self.assertCountEqual(completed, ["east", "west"])
        self.assertEqual((state.stop_reason, state.deadlocks_resolved, state.unresolved_deadlocks),
                         (StopReason.ALL_ORDERS_COMPLETE, 1, ()))
        self.assertTrue(all(record.assignment.generation == 1 for record in state.orders))
        self.assertEqual(simulation.summary().deadlocks_resolved, 1)

    def test_no_refuge_deadlock_is_reported_at_cap(self):
        scenario = self.load({
            "grid": [["floor", "floor"], ["dock", "blocked"]],
            "robots": [robot_spec("A", 0, 0), robot_spec("B", 0, 1)],
            "orders": [parcel_spec("east", [0, 0], [0, 1]), parcel_spec("west", [0, 1], [0, 0])],
            "max_ticks": 7,
        })
        simulation = Simulation(scenario, seed=0)
        final = simulation.run()
        self.assertEqual((final.tick, final.stop_reason), (7, StopReason.TICK_LIMIT))
        summary = simulation.summary()
        self.assertEqual((summary.deadlocks_resolved, summary.delivered_orders, summary.assigned_orders),
                         (0, 0, 2))
        self.assertEqual((final.unresolved_deadlocks, final.deadlocks_resolved), ((("A", "B"),), 0))
        self.assertEqual([record.status for record in final.orders], [OrderStatus.IN_PROGRESS] * 2)
        self.assertEqual([record.assignee_id for record in final.orders], ["A", "B"])

    def test_four_robot_types_finish_and_results_ignore_fleet_order(self):
        data = json.loads(BASELINE.read_text(encoding="utf-8"))
        data["robots"].append(robot_spec("P2", 0, 2, kind="priority_picker"))
        data["orders"].append(parcel_spec("O4", [0, 2], [1, 2]))
        scenario = self.load(data)
        final = Simulation(scenario, seed=0).run()
        reordered = replace(scenario, robots=tuple(reversed(scenario.robots)))
        self.assertEqual(final, Simulation(reordered, seed=0).run())
        self.assertEqual(final.stop_reason, StopReason.ALL_ORDERS_COMPLETE)
        self.assertEqual([record.assignee_id for record in final.orders], ["P1", "F1", "D1", "P2"])
        self.assertEqual([robot.type for robot in final.robots],
                         ["drone_scanner", "heavy_forklift", "picker", "priority_picker"])

    def test_rejects_invalid_seed_tick_cap_and_missing_run_energy(self):
        scenario = load_scenario(BASELINE)
        for seed in (True, 1.0, "1"):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, "seed"):
                Simulation(scenario, seed=seed)
        with self.assertRaisesRegex(ValueError, "max_ticks"):
            Simulation(replace(scenario, max_ticks=False), seed=0)
        without_energy = replace(scenario, robots=(replace(scenario.robots[0], energy=None),))
        with self.assertRaisesRegex(ScenarioError, "P1.*requires energy"):
            Simulation(without_energy, seed=0)
