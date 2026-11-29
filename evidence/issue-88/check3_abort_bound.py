#!/usr/bin/env python3
"""#88 check 3 — numeric abort/cancel bound.

Sends a NavigateToPose goal on the public action, waits until the base is actually
moving, cancels it, and measures:
  - time from the cancel request to the base being at rest (|v| below eps for a hold window)
  - distance travelled after the cancel request
  - terminal action status and whether it is CANCELED or ABORTED

Repeats N times, computing a distribution rather than one sample, because "it stopped"
is not the bound the issue asks for.

Usage: python3 check3_abort_bound.py [runs]   (default 3)
"""
import json
import math
import os
import sys
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import Twist
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node

EPS = 0.01          # m/s treated as rest
HOLD_S = 0.4        # rest must hold this long to count
GOAL_AHEAD_M = 2.0  # goal this far ahead of the current pose
MAX_WAIT_MOVE = 25.0
MAX_WAIT_REST = 30.0

STATUS = {
    0: "UNKNOWN", 1: "ACCEPTED", 2: "EXECUTING", 3: "CANCELING",
    4: "SUCCEEDED", 5: "CANCELED", 6: "ABORTED",
}


class Probe(Node):
    def __init__(self):
        super().__init__("check3_abort_bound")
        self.samples = []     # (t, speed)
        self.pose = None
        self.create_subscription(Odometry, "/odom", self.on_odom, 50)
        self.client = ActionClient(self, NavigateToPose, "navigate_to_pose")

    def on_odom(self, m):
        v = m.twist.twist.linear
        self.samples.append((time.time(), math.hypot(v.x, v.y)))
        p = m.pose.pose.position
        self.pose = (p.x, p.y, m.pose.pose.orientation)

    def speed(self):
        return self.samples[-1][1] if self.samples else 0.0


def wait_for(node, future, timeout):
    """Poll a future while servicing the node exactly once per pass (no second executor)."""
    t0 = time.time()
    while not future.done() and time.time() - t0 < timeout:
        rclpy.spin_once(node, timeout_sec=0.05)
    return future.done()


def one_run(node, idx):
    # goal ahead of the current pose, keeping the current yaw
    x, y, q = node.pose
    goal = NavigateToPose.Goal()
    goal.pose.header.frame_id = "map"
    goal.pose.header.stamp = node.get_clock().now().to_msg()
    goal.pose.pose.position.x = x + GOAL_AHEAD_M
    goal.pose.pose.position.y = y
    goal.pose.pose.orientation = q

    if not node.client.wait_for_server(timeout_sec=10.0):
        return {"run": idx, "error": "action server unavailable"}

    send = node.client.send_goal_async(goal)
    wait_for(node, send, 10.0)
    handle = send.result()
    if handle is None or not handle.accepted:
        return {"run": idx, "error": "goal not accepted", "accepted": bool(handle and handle.accepted)}

    t_start = time.time()
    while time.time() - t_start < MAX_WAIT_MOVE:
        rclpy.spin_once(node, timeout_sec=0.05)
        if node.speed() > 0.12:
            break
    moved = node.speed() > 0.12

    pos_at_cancel = node.pose[:2]
    speed_at_cancel = node.speed()
    t_cancel = time.time()
    cancel = handle.cancel_goal_async()
    wait_for(node, cancel, 5.0)

    # rest = speed below eps held for HOLD_S
    rest_at = None
    deadline = time.time() + MAX_WAIT_REST
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.02)
        recent = [(t, v) for (t, v) in node.samples if t >= time.time() - HOLD_S]
        if recent and all(v <= EPS for (_, v) in recent):
            rest_at = recent[0][0]
            break

    pos_at_rest = node.pose[:2]
    travel = None
    if pos_at_rest:
        travel = round(math.dist(pos_at_cancel, pos_at_rest), 4)

    # terminal status
    res = handle.get_result_async()
    wait_for(node, res, 25.0)
    status = None
    if res.done() and res.result():
        status = res.result().status

    return {
        "run": idx,
        "moved_before_cancel": moved,
        "speed_at_cancel_mps": round(speed_at_cancel, 3),
        "cancel_to_rest_ms": round((rest_at - t_cancel) * 1000, 1) if rest_at else None,
        "travel_after_cancel_m": travel,
        "terminal_status": STATUS.get(status, status),
    }


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    rclpy.init()
    node = Probe()

    # collect odometry for a moment without a competing executor
    t0 = time.time()
    while time.time() - t0 < 3.0:
        rclpy.spin_once(node, timeout_sec=0.05)

    out = []
    for i in range(1, runs + 1):
        r = one_run(node, i)
        out.append(r)
        print(f"run {i}: {r}", flush=True)
        t_settle = time.time()
        while time.time() - t_settle < 2.0:
            rclpy.spin_once(node, timeout_sec=0.05)

    bounded = [r["cancel_to_rest_ms"] for r in out if r.get("cancel_to_rest_ms")]
    summary = {
        "runs": len(out),
        "results": out,
        "cancel_to_rest_ms": {
            "min": min(bounded) if bounded else None,
            "max": max(bounded) if bounded else None,
            "all": bounded,
        },
        "travel_after_cancel_m": [r.get("travel_after_cancel_m") for r in out],
        "terminal_statuses": [r.get("terminal_status") for r in out],
    }
    print(json.dumps(summary, indent=2), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
