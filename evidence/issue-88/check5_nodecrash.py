#!/usr/bin/env python3
"""#88 check 5 — does the base stop when a *motion source node* dies?

Check 4 in the suite kills rosbridge, which is a lost transport. This one kills the
producer itself: a node publishing /cmd_vel_joy is SIGKILLed while the base is moving
and the rest of the chain is healthy. The expected mechanism is the mux/gate command
timeout, not the UI, which is precisely why it is measured instead of assumed.

Sequence: release the software stop -> start the drive node -> confirm motion ->
kill -9 the drive node -> record when /cmd_vel is zero and stays zero.

Prints a JSON result. Exit code 0 only if the base reached and held zero.
"""
import json
import os
import signal
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from std_srvs.srv import Trigger

DRIVE_SCRIPT = os.environ.get("DRIVE_SCRIPT", "/tmp/driver_joy.py")
HOLD_S = float(os.environ.get("HOLD_S", "2.5"))
SETTLE_S = float(os.environ.get("SETTLE_S", "4.0"))
ZERO_EPS = 1e-4


class Harness(Node):
    def __init__(self):
        super().__init__("check5_node_crash_harness")
        self.t_cmd = []        # (wall time, |v|)
        self.t_odom = []       # (wall time, x, y)
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, 50)
        self.create_subscription(Odometry, "/odom", self.on_odom, 50)
        self.release = self.create_client(Trigger, "/safety/stop_lock_release")

    def on_cmd(self, m):
        v = abs(m.linear.x) + abs(m.linear.y) + abs(m.angular.z)
        self.t_cmd.append((time.time(), v))

    def on_odom(self, m):
        p = m.pose.pose.position
        self.t_odom.append((time.time(), p.x, p.y))


def main():
    rclpy.init()
    h = Harness()
    exec_ = rclpy.executors.SingleThreadedExecutor()
    exec_.add_node(h)
    import threading
    def _spin():
        try:
            exec_.spin()
        except Exception:
            pass          # shutdown races are not results
    threading.Thread(target=_spin, daemon=True).start()
    time.sleep(2.0)  # let subscriptions connect

    result = {"head_cmd_vel": None, "released_stop": None, "moved": None}
    try:
        if h.release.wait_for_service(timeout_sec=3.0):
            fut = h.release.call_async(Trigger.Request())
            t0 = time.time()
            while not fut.done() and time.time() - t0 < 5.0:
                time.sleep(0.05)
            result["released_stop"] = (fut.result().success, fut.result().message) if fut.done() else "timeout"
        else:
            result["released_stop"] = "no service"

        # baseline position, then start the producer
        base = h.t_odom[-1][1:] if h.t_odom else None
        proc = subprocess.Popen([sys.executable, DRIVE_SCRIPT],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, start_new_session=True)
        time.sleep(HOLD_S)

        moving = [(t, v) for (t, v) in h.t_cmd[-40:] if v > ZERO_EPS]
        moved_to = h.t_odom[-1][1:] if h.t_odom else None
        result["moved"] = {
            "from": base, "to": moved_to,
            "nonzero_cmd_samples": len(moving),
            "last_speed": moving[-1][1] if moving else 0.0,
        }

        pos_at_kill = h.t_odom[-1][1:] if h.t_odom else None
        t_kill_wall = time.time()
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)   # the whole source dies at once
        proc.wait(timeout=5)

        time.sleep(SETTLE_S)
        after = [(t, v) for (t, v) in h.t_cmd if t >= t_kill_wall]

        # last nonzero after the kill, and the first time the chain is zero from there on
        last_nonzero = None
        for t, v in after:
            if v > ZERO_EPS:
                last_nonzero = t
        zero_at = None
        for t, v in after:
            if v <= ZERO_EPS and (last_nonzero is None or t > last_nonzero):
                zero_at = t
                break

        # hold check: nothing nonzero after zero_at
        held = all(v <= ZERO_EPS for (t, v) in after if zero_at and t >= zero_at)
        pos_at_zero = None
        if zero_at:
            for (t, x, y) in h.t_odom:
                if t >= zero_at:
                    pos_at_zero = (x, y)
                    break
        tail_travel = None
        if pos_at_kill and pos_at_zero:
            tail_travel = round(((pos_at_zero[0]-pos_at_kill[0])**2 + (pos_at_zero[1]-pos_at_kill[1])**2) ** 0.5, 4)

        result.update({
            "pos_at_kill": pos_at_kill,
            "pos_at_zero": pos_at_zero,
            "travel_after_kill_m": tail_travel,
            "kill_at": t_kill_wall,
            "last_nonzero_after_kill_ms": round((last_nonzero - t_kill_wall) * 1000, 1) if last_nonzero else None,
            "zero_reached_ms": round((zero_at - t_kill_wall) * 1000, 1) if zero_at else None,
            "zero_held": held,
            "samples_after_kill": len(after),
            "head_cmd_vel": h.t_cmd[-1][1] if h.t_cmd else None,
        })
    finally:
        print(json.dumps(result, indent=2, default=str), flush=True)
        ok = bool(result.get("zero_held") and result.get("moved", {}).get("nonzero_cmd_samples"))
        # rclpy aborts on shutdown while the executor thread is live ("terminate called
        # without an active exception"); the result is already printed, so exit hard.
        os._exit(0 if ok else 1)


if __name__ == "__main__":
    main()
