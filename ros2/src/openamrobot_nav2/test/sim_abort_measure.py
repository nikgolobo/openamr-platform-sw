#!/usr/bin/env python3
"""Measure Nav2 goal-abort bound in the headless sim (#88 group B, dev evidence).

Sends a NavigateToPose goal, waits until the base reaches ~cruise, then cancels
the goal mid-motion and measures stop distance + latency from /odom. Exercises
the real abort path bt_navigator -> controller -> cmd_vel -> base.

Development evidence only (openAMRobot rules: simulation is not safety
acceptance). Recorded-command measurement, not a CI test.

Prereq (server-only, headless):
  ros2 launch openamrobot_bringup bringup.launch.py sim:=true gui:=false
Notes when bringing this up headless:
  - /scan_filtered can be empty (scan_body_filter published nothing in a
    headless run); relay it to feed the costmaps:  ros2 run topic_tools relay /scan /scan_filtered
  - The safety gate starts fail-closed; this script releases Stop first, but the
    D-13 discovery grace (~2 s) may need a retry before release succeeds.
Run:  python3 ros2/src/openamrobot_nav2/test/sim_abort_measure.py
"""
import time
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from nav_msgs.msg import Odometry
from std_srvs.srv import Trigger
from nav2_msgs.action import NavigateToPose

GOAL_X = 2.0
MOVE_EPS = 0.15   # m/s: abort once near cruise (0.2), not early acceleration
STOP_EPS = 0.01   # m/s: considered stopped


def main():
    rclpy.init()
    n = Node("sim_abort_measure")
    st = {"x": None, "vx": 0.0}
    n.create_subscription(Odometry, "/odom",
                          lambda m: st.update(x=m.pose.pose.position.x, vx=m.twist.twist.linear.x), 10)
    ac = ActionClient(n, NavigateToPose, "/navigate_to_pose")

    def spin(sec, cond=None):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            rclpy.spin_once(n, timeout_sec=0.02)
            if cond and cond():
                return True
        return False

    if not ac.wait_for_server(timeout_sec=10.0):
        print("NO /navigate_to_pose action server — nav2 not active"); raise SystemExit(1)

    # Release the fail-closed stop gate (retry: D-13 grace may not have elapsed).
    rel = n.create_client(Trigger, "/safety/stop_lock_release")
    if not rel.wait_for_service(timeout_sec=8.0):
        print("no /safety/stop_lock_release service"); raise SystemExit(1)
    resp = None
    for _ in range(8):
        rf = rel.call_async(Trigger.Request())
        spin(3, cond=lambda: rf.done())
        if rf.done() and rf.result().success:
            resp = rf.result(); break
        spin(2)
    if not resp:
        print("could not release Stop"); raise SystemExit(1)
    spin(1.0)

    goal = NavigateToPose.Goal()
    goal.pose.header.frame_id = "map"
    goal.pose.header.stamp = n.get_clock().now().to_msg()
    goal.pose.pose.position.x = GOAL_X
    goal.pose.pose.orientation.w = 1.0
    sf = ac.send_goal_async(goal)
    spin(10, cond=lambda: sf.done())
    if not sf.done() or not sf.result().accepted:
        print("goal rejected by nav2"); raise SystemExit(1)
    gh = sf.result()

    if not spin(30, cond=lambda: st["vx"] is not None and abs(st["vx"]) > MOVE_EPS):
        print(f"base never reached cruise (vx={st['vx']})"); raise SystemExit(1)

    x_abort = st["x"]; v_abort = st["vx"]; t_abort = time.monotonic()
    cf = gh.cancel_goal_async()
    spin(5, cond=lambda: cf.done())
    cancelled = cf.done() and len(cf.result().goals_canceling) > 0

    t_zero = None
    end = time.monotonic() + 3.0
    while time.monotonic() < end:
        rclpy.spin_once(n, timeout_sec=0.02)
        if t_zero is None and st["vx"] is not None and abs(st["vx"]) < STOP_EPS:
            t_zero = time.monotonic()
        if t_zero is not None and time.monotonic() > t_zero + 0.2:
            break
        time.sleep(0.02)
    rsf = gh.get_result_async()
    spin(5, cond=lambda: rsf.done())
    status = rsf.result().status if rsf.done() else "n/a"

    print("=== abort bound (full Nav2 goal abort) ===")
    print(f"  v_at_abort={v_abort:.3f} m/s  cancel_accepted={cancelled}")
    print(f"  stop_distance={st['x'] - x_abort:.4f} m")
    print(f"  stop_latency={None if not t_zero else round(t_zero - t_abort, 3)} s")
    print(f"  goal_final_status={status}  (4=CANCELED, 5=ABORTED)")
    rclpy.shutdown()


if __name__ == "__main__":
    main()
