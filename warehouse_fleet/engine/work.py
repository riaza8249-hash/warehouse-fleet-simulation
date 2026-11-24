"""A single order-work tick connecting dispatch, approved movement and service."""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from ..domain.orders import Assignment, OrderKind, OrderQueue, OrderRecord, OrderStatus
from ..domain.robots import Robot, RobotState
from .dispatch import Dispatcher, route_to_work
from .movement import MoveIntent, MovementCoordinator
from .navigation import Route


@dataclass(frozen=True, slots=True)
class WorkStep:
    assignments: tuple[Assignment, ...]
    moves: tuple[MoveIntent, ...]
    services: tuple[OrderRecord, ...]


class OrderWork:
    """Run one explicitly numbered tick of order work for a fixed fleet."""

    def __init__(self, queue: OrderQueue, robots: Iterable[Robot]) -> None:
        self._queue = queue
        self._robots = tuple(sorted(robots, key=lambda robot: robot.id))
        self._by_id = {robot.id: robot for robot in self._robots}
        if len(self._by_id) != len(self._robots):
            raise ValueError("order-work fleet contains duplicate robot IDs")
        self._dispatcher = Dispatcher()
        self._movement = MovementCoordinator(queue.warehouse)

    def step(self, tick: int) -> WorkStep:
        queue = self._queue
        if type(tick) is not int or tick < queue.latest_tick:
            raise ValueError("work tick must be an integer at or after the latest queue update")
        proposals = self._dispatcher.propose_assignments(queue, self._robots)
        self._movement.begin_tick(tick, self._robots)
        assignments: list[Assignment] = []
        routes: dict[str, Route | None] = {}
        for proposal in proposals:
            robot = self._by_id[proposal.robot_id]
            assignments.append(queue.assign(proposal.order_id, robot, tick=tick))
            robot.transition(RobotState.WORKING)
            routes[robot.id] = proposal.route

        active = {
            robot.id: record
            for robot in self._robots
            if robot.state is RobotState.WORKING
            and (record := queue.active_for(robot.id)) is not None
        }
        intents = []
        for robot_id, record in active.items():
            robot = self._by_id[robot_id]
            if robot_id not in routes:
                routes[robot_id] = route_to_work(queue.warehouse, robot, record)
            route = routes[robot_id]
            if route is not None and len(route) > 1:
                intents.append(MoveIntent(robot.id, robot.layer, robot.location, route[1]))

        alternates = []
        for decision in self._movement.request(intents):
            if decision.approved or decision.blocker_id is None:
                continue
            intent = decision.intent
            robot = self._by_id[intent.robot_id]
            route = route_to_work(queue.warehouse, robot, active[robot.id], excluded={intent.target})
            if route is not None:
                routes[robot.id] = route
                if len(route) > 1:
                    alternates.append(replace(intent, target=route[1]))
        if alternates:
            self._movement.request(alternates)
        moves = self._movement.commit_batch()

        services = []
        for robot_id, record in active.items():
            robot = self._by_id[robot_id]
            route = routes[robot_id]
            if route is None or robot.location != route[-1] or record.assignment is None:
                continue
            if record.order.kind is OrderKind.PARCEL and record.status is OrderStatus.ASSIGNED:
                services.append(queue.pickup(record.assignment, robot, tick=tick))
            else:
                services.append(queue.complete(record.assignment, robot, tick=tick))
                robot.transition(RobotState.IDLE)
        return WorkStep(tuple(assignments), moves, tuple(services))
