import unittest

from warehouse_fleet.domain.grid import CellKind, Layer, Location, Position
from warehouse_fleet.domain.robots import DroneScanner, HeavyForklift, PickerRobot, Robot


class BaselineRobotTests(unittest.TestCase):
    def test_static_terrain_and_work_capabilities(self):
        cases = (
            (PickerRobot, Layer.GROUND, {CellKind.FLOOR, CellKind.NARROW_AISLE, CellKind.DOCK},
             {("parcel", "small")}),
            (HeavyForklift, Layer.GROUND, {CellKind.FLOOR, CellKind.DOCK},
             {("parcel", "large")}),
            (DroneScanner, Layer.AIR, set(CellKind), {("scan", None)}),
        )
        work = (
            ("parcel", "small"), ("parcel", "large"), ("parcel", None),
            ("scan", None), ("scan", "small"), ("scan", "large"),
        )
        for robot_class, layer, terrain, eligible_work in cases:
            with self.subTest(robot=robot_class.__name__):
                robot: Robot = robot_class(
                    "R1", Position(Location(0, 0), layer), capacity=20, battery=20
                )
                self.assertIs(robot.layer, layer)
                self.assertEqual({kind for kind in CellKind if robot.can_enter(kind)}, terrain)
                self.assertEqual(
                    {(kind, load) for kind, load in work if robot.can_service(kind, load)},
                    eligible_work,
                )

    def test_fixed_layers_reject_incompatible_poses(self):
        for robot_class, wrong_layer in (
            (PickerRobot, Layer.AIR), (HeavyForklift, Layer.AIR), (DroneScanner, Layer.GROUND)
        ):
            with self.subTest(robot=robot_class.__name__), self.assertRaisesRegex(
                ValueError, "requires the .* layer"
            ):
                robot_class(
                    "R1", Position(Location(0, 0), wrong_layer), capacity=20, battery=20
                )
