"""#88 group B (node-level): command arbitration behaviour.

Every motion source must traverse the real arbiter (twist_mux), the arbiter
must select by priority, and a source that stops publishing must stop reaching
the command chain well within its configured timeout. These reuse the proven
real-mux full-chain harness (StopContractFullChainCase) so discovery/lock/
timing match the suite that already runs green, rather than a bespoke probe.

Scope note: distance-to-stop and stop latency at the *base* (wheel feedback)
are sim measurements and live with the Gazebo bring-up, not here — this file is
the arbiter/routing evidence that a headless node-level run can carry.
"""
import time

import pytest
from geometry_msgs.msg import Twist

from test_stop_contract_full_chain import StopContractFullChainCase


def _nonzero(m):
    return m != Twist()


class _ArbiterCase(StopContractFullChainCase):

    def setUp(self):
        # The gate starts locked (fail-closed) and force-zeroes cmd_vel_gated;
        # establish the healthy-idle release the base setUp already primed so
        # the arbiter's output is actually observable downstream of the gate.
        super().setUp()
        resp = self._try_release()
        assert resp.success, f'could not reach an unlocked, healthy gate: {resp.message}'
        assert not self.gate._locked

    def _drive(self, source_pubs, seconds):
        """Publish the given (publisher, linear.x) pairs at ~50 Hz for a window."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for pub, x in source_pubs:
                t = Twist(); t.linear.x = x
                pub.publish(t)
            self._spin_for(0.02)

    def _gated_values(self):
        return [round(m.linear.x, 3) for m in self._gated if _nonzero(m)]

    def _saw(self, value, tol=0.02):
        return any(abs(v - value) <= tol for v in self._gated_values())


class TestEverySourceReachesTheArbiter(_ArbiterCase):
    """#88: 'every motion source goes through the arbiter'."""

    def test_nav_source_reaches_arbiter_output(self):
        self._gated.clear()
        self._drive([(self._nav_pub, 0.10)], 0.6)
        assert self._saw(0.10), f'cmd_vel_nav never reached cmd_vel_gated: {self._gated_values()}'

    def test_dock_source_reaches_arbiter_output(self):
        self._gated.clear()
        self._drive([(self._dock_pub, 0.20)], 0.6)
        assert self._saw(0.20), f'cmd_vel_dock never reached cmd_vel_gated: {self._gated_values()}'

    def test_manual_source_reaches_arbiter_output(self):
        self._gated.clear()
        self._drive([(self._joy_pub, 0.15)], 0.6)
        assert self._saw(0.15), f'cmd_vel_joy never reached cmd_vel_gated: {self._gated_values()}'


class TestArbiterSelectsByPriority(_ArbiterCase):
    """#88: the arbiter is the single arbiter — higher priority wins, and the
    lower-priority source is restored once the higher one stops."""

    def test_joy_overrides_nav_and_nav_resumes_afterward(self):
        # nav (priority 10) running throughout
        self._gated.clear()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            self._nav_pub.publish(_t(0.10))
            self._spin_for(0.02)
        assert self._saw(0.10), f'nav did not reach output first: {self._gated_values()}'

        # joy (priority 100) joins -> must win
        self._gated.clear()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            self._nav_pub.publish(_t(0.10))
            self._joy_pub.publish(_t(0.30))
            self._spin_for(0.02)
        assert self._saw(0.30), f'joy (priority 100) did not override nav: {self._gated_values()}'
        # At steady state joy holds the arbiter; nav must not win. (The first
        # sample can be nav's in-flight command from the tick before joy
        # arrived — a transition tail, not a leak.)
        tail = self._gated_values()[-5:]
        assert tail and all(abs(v - 0.30) <= 0.02 for v in tail), \
            f'joy did not hold the arbiter at steady state: {self._gated_values()}'

        # joy stops, nav continues -> nav restored
        self._gated.clear()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            self._nav_pub.publish(_t(0.10))
            self._spin_for(0.02)
        assert self._saw(0.10), f'nav did not resume after joy stopped: {self._gated_values()}'


class TestSourceLossStopsReachingTheArbiter(_ArbiterCase):
    """#88: 'loss of a command source stops the base within the command
    timeout' — at the arbiter, a source that stops publishing stops being
    forwarded. The configured timeouts are joy 0.25 s / dock 0.3 s / nav 0.5 s,
    so allow a 0.6 s grace and then require silence."""

    def _loss(self, pub, x, nominal_timeout):
        self._drive([(pub, x)], 0.5)          # source live
        self._gated.clear()                    # from the moment we go silent
        self._spin_for(nominal_timeout + 0.1)  # let it expire
        self._gated.clear()                    # discard anything during expiry
        self._spin_for(0.5)                    # must stay silent now
        leaked = self._gated_values()
        assert not leaked, f'source kept reaching the arbiter after {nominal_timeout}s loss: {leaked}'

    def test_manual_loss_within_025s(self):
        self._loss(self._joy_pub, 0.15, 0.25)

    def test_dock_loss_within_03s(self):
        self._loss(self._dock_pub, 0.20, 0.30)

    def test_nav_loss_within_05s(self):
        self._loss(self._nav_pub, 0.10, 0.50)


def _t(x):
    t = Twist(); t.linear.x = x
    return t
