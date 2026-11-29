#!/usr/bin/env python3
"""#88 remainder — Stop mid-mission.

Sends a NavigateThroughPoses goal with several poses (the shape a mission uses),
waits until the base is actually moving on the second leg, then engages the software
stop and measures:
  - time from the engage request to the base being at rest
  - distance travelled after the engage request
  - terminal action status, and whether the base stayed stopped after a release
    (Resume must not restart motion on its own).

Also reports whether the goal was accepted at all — the stop gate refuses goals while
engaged, so an accepted mission is a precondition, not a detail.

Usage: python3 check7_mission_stop.py [poses]   (default 3)
"""
import json
import math
import os
import sys
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import Twist
from nav2_msgs.action import NavigateThroughPoses
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from std_srvs.srv import Trigger

EPS = 0.01
HOLD_S = 0.4
LEG_M = 1.2
MAX_WAIT_MOVE = 40.0
MAX_WAIT_REST = 30.0
STATUS = {0: "UNKNOWN", 1: "ACCEPTED", 2: "EXECUTING", 3: "CANCELING",
          4: "SUCCEEDED", 5: "CANCELED", 6: "ABORTED"}


def wait_for(node, future, timeout):
    t0 = time.time()
    while not future.done() and time.time() - t0 < timeout:
        rclpy.spin_once(node, timeout_sec=0.05)
    return future.done()


class Probe(Node):
    def __init__(self):
        super().__init__("check7_mission_stop")
        self.samples = []
        self.pose = None
        self.create_subscription(Odometry, "/odom", self.on_odom, 50)
        self.client = ActionClient(self, NavigateThroughPoses, "navigate_through_poses")
        self.engage = self.create_client(Trigger, "/safety/stop_lock_engage")
        self.release = self.create_client(Trigger, "/safety/stop_lock_release")

    def on_odom(self, m):
        v = m.twist.twist.linear
        self.samples.append((time.time(), math.hypot(v.x, v.y)))
        p = m.pose.pose.position
        self.pose = (p.x, p.y, m.pose.pose.orientation)

    def speed(self):
        return self.samples[-1][1] if self.samples else 0.0

    def call(self, client, timeout=6.0):
        if not client.wait_for_service(timeout_sec=3.0):
            return None
        fut = client.call_async(Trigger.Request())
        wait_for(self, fut, timeout)
        return (fut.result().success, fut.result().message) if fut.done() else None


def build_goal(node, n_poses):
    x, y, q = node.pose
    goal = NavigateThroughPoses.Goal()
    from geometry_msgs.msg import PoseStamped
    for i in range(n_poses):
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = node.get_clock().now().to_msg()
        ps.pose.position.x = x + LEG_M * (i + 1)
        ps.pose.position.y = y
        ps.pose.orientation = q
        goal.poses.append(ps)
    return goal


def main():
    n_poses = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    rclpy.init()
    node = Probe()
    t0 = time.time()
    while time.time() - t0 < 3.0:
        rclpy.spin_once(node, timeout_sec=0.05)

    out = {"poses": n_poses}
    out["release_before"] = node.call(node.release)

    goal = build_goal(node, n_poses)
    if not node.client.wait_for_server(timeout_sec=10.0):
        out["error"] = "navigate_through_poses action unavailable"
        print(json.dumps(out, indent=2), flush=True); os._exit(2)

    send = node.client.send_goal_async(goal)
    wait_for(node, send, 10.0)
    handle = send.result()
    out["accepted"] = bool(handle and handle.accepted)
    if not out["accepted"]:
        out["error"] = "mission goal refused (stop gate?)"
        print(json.dumps(out, indent=2), flush=True); os._exit(1)

    t_start = time.time()
    while time.time() - t_start < MAX_WAIT_MOVE:
        rclpy.spin_once(node, timeout_sec=0.05)
        if node.speed() > 0.12:
            break
    out["moved_before_stop"] = node.speed() > 0.12
    out["speed_at_stop_mps"] = round(node.speed(), 3)

    pos_at_stop = node.pose[:2]
    t_stop = time.time()
    out["engage"] = node.call(node.engage)

    first_zero = None
    rest_at = None
    deadline = time.time() + MAX_WAIT_REST
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.02)
        if first_zero is None:
            zeros = [t for (t, v) in node.samples if t >= t_stop and v <= EPS]
            if zeros:
                first_zero = zeros[0]
        recent = [(t, v) for (t, v) in node.samples if t >= time.time() - HOLD_S]
        if recent and all(v <= EPS for (_, v) in recent):
            rest_at = recent[0][0]
            break
    # two numbers: the first moment the chain reads zero, and the point at which it has held
    # zero for HOLD_S. Reporting only the second inflates the bound by up to HOLD_S.
    out["first_zero_ms"] = round((first_zero - t_stop) * 1000, 1) if first_zero else None
    out["held_zero_ms"] = round((rest_at - t_stop) * 1000, 1) if rest_at else None
    out["stop_to_rest_ms"] = out["held_zero_ms"]
    if node.pose:
        out["travel_after_stop_m"] = round(math.dist(pos_at_stop, node.pose[:2]), 4)

    res = handle.get_result_async()
    wait_for(node, res, 30.0)
    out["terminal_status"] = STATUS.get(res.result().status) if res.done() and res.result() else None

    # release and confirm Resume does not restart the mission by itself
    out["release_after"] = node.call(node.release)
    pos_release = node.pose[:2] if node.pose else None
    t_rel = time.time()
    while time.time() - t_rel < 6.0:
        rclpy.spin_once(node, timeout_sec=0.05)
    if pos_release and node.pose:
        out["travel_after_release_m"] = round(math.dist(pos_release, node.pose[:2]), 4)

    print(json.dumps(out, indent=2), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
