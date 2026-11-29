#!/usr/bin/env python3
"""Drive node for the #88 check-5 (stop after a motion-source crash) test.

Publishes a constant Twist on cmd_vel_joy at 10 Hz, like a teleop source would.
It is killed with SIGKILL by the harness; it does not clean up after itself.
"""
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist

SPEED = float(__import__("os").environ.get("DRIVE_SPEED", "0.15"))


class Driver(Node):
    def __init__(self):
        super().__init__("check5_drive_source")
        self.pub = self.create_publisher(Twist, "/cmd_vel_joy", 10)
        self.timer = self.create_timer(0.1, self.tick)
        self.n = 0

    def tick(self):
        m = Twist()
        m.linear.x = SPEED
        self.pub.publish(m)
        self.n += 1
        if self.n % 10 == 0:
            print(f"published {self.n} on /cmd_vel_joy x={SPEED}", flush=True)


def main():
    rclpy.init()
    node = Driver()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass


if __name__ == "__main__":
    main()
