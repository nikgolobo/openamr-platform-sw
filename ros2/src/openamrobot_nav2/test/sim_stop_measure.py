#!/usr/bin/env python3
"""Measure base stop distance + latency in the headless Gazebo sim (#88 group B).

Development evidence only (openAMRobot rules: simulation is not safety
acceptance; robot acceptance happens in the integration window). This is a
recorded-command measurement, not a CI test — it needs the sim + Nav2 deps up.

Prereq:
  ros2 launch openamrobot_gazebo gz_simulator.launch.py gui:=false   # server-only, headless
Run:
  python3 ros2/src/openamrobot_nav2/test/sim_stop_measure.py
Chain: driver -> velocity_smoother (shipped max_decel -2.5, max_vel 0.20) -> base.
Reads /odom for travel + velocity. Prints drive distance, stop distance, stop latency.
"""
import os, signal, subprocess, time
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

_HERE = os.path.dirname(os.path.abspath(__file__))
NAV_PARAMS = os.path.join(_HERE, "..", "config", "nav2_params.yaml")
RAW = "/sim_cmd_raw"
DRIVE_SPEED = 0.2
DRIVE_SECONDS = 1.5
STOP_VEL_EPS = 0.01


def main():
    smoother = subprocess.Popen(
        ["ros2", "run", "nav2_velocity_smoother", "velocity_smoother", "--ros-args",
         "--params-file", NAV_PARAMS,
         "-r", f"cmd_vel:={RAW}", "-r", "cmd_vel_smoothed:=/cmd_vel"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        rclpy.init()
        n = Node("sim_stop_measure")
        pub = n.create_publisher(Twist, RAW, 10)
        st = {"x": None, "vx": 0.0}
        n.create_subscription(Odometry, "/odom",
                              lambda m: st.update(x=m.pose.pose.position.x, vx=m.twist.twist.linear.x), 10)

        def spin(sec):
            end = time.monotonic() + sec
            while time.monotonic() < end:
                rclpy.spin_once(n, timeout_sec=0.01)

        spin(2.5)
        for tr in ("configure", "activate"):  # velocity_smoother is a lifecycle node
            subprocess.run(["ros2", "lifecycle", "set", "/velocity_smoother", tr],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        spin(1.5)
        if st["x"] is None:
            print("NO /odom — is the sim running?"); raise SystemExit(1)

        x0 = st["x"]
        end = time.monotonic() + DRIVE_SECONDS
        while time.monotonic() < end:
            t = Twist(); t.linear.x = DRIVE_SPEED
            pub.publish(t); rclpy.spin_once(n, timeout_sec=0.02); time.sleep(0.02)
        x_stopcmd = st["x"]; v_before = st["vx"]; t_stopcmd = time.monotonic()

        t_zero = None
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            pub.publish(Twist()); rclpy.spin_once(n, timeout_sec=0.02)
            if t_zero is None and st["vx"] is not None and abs(st["vx"]) < STOP_VEL_EPS:
                t_zero = time.monotonic()
            if t_zero is not None and time.monotonic() > t_zero + 0.2:
                break
            time.sleep(0.02)

        print("=== full-chain stop (driver->velocity_smoother->base) ===")
        print(f"  drive_cmd={DRIVE_SPEED} m/s  v_before_stop={v_before:.3f} m/s")
        print(f"  distance_driving={x_stopcmd - x0:.4f} m")
        print(f"  stop_distance={st['x'] - x_stopcmd:.4f} m")
        print(f"  stop_latency={None if not t_zero else round(t_zero - t_stopcmd, 3)} s")
    finally:
        try:
            os.killpg(smoother.pid, signal.SIGINT); time.sleep(0.5); os.killpg(smoother.pid, signal.SIGKILL)
        except Exception:
            pass
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()
