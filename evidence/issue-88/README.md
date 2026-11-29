# Issue #88 — simulation evidence suite for stop, abort and command arbitration

Packaging of the five checks in openAMRobot/openamr-platform-sw#88, each with the harness that
produced it, the command that runs it, the recorded log, and the measured result. Gaps are listed as
gaps, with the procedure that would close them — nothing here is marked passed without a log.

Measured on the exact merged pair:

| | |
|---|---|
| platform `openamr-platform-sw` | `3aa17d2f` — merge commit `98654688`, tree `8bfd32c3` |
| UI `openamrobot-ui` | `21e95b9e` — merge commit `8df8415e`, tree `6f0785ea` |

Both merge commits carry the tree SHA of the measured head, so the code that was measured is the code
that merged — not "the same branch".

Environment: Ubuntu 24.04, ROS 2 Jazzy, Gazebo headless under Xvfb with software GL (no GPU),
CycloneDDS, `MaxAutoParticipantIndex=256` with `/dev/shm/cdds*` cleared. All figures below are from a
single clock (the VM's), with the UI, rosbridge and the ROS graph on the same host.

**These are simulation results. They are not safety acceptance and they are not evidence about
hardware.** Acceptance on the robot happens in the integration window, with the base off the ground
and the hardwired stop chain tested on its own record.

## The five checks

| # | Check (#88 wording) | Harness | Command | Log | Result | Status |
|---|---|---|---|---|---|---|
| 1 | stop latency and distance | `ui50_stop_mid_drive.js` + `ui_path_verify.py` | `./run.sh 1` | `logs/hops5.txt`, `hops6.txt`, `hops7.txt` | Stop at 0.1667 m/s: last nonzero command **−86 ms** at `/ui/cmd_vel`, **−12 ms** at `/cmd_vel`; nothing after the lock; whole run 0.0633 m; traced stop 0.12 s / 0.012 m | **measured** |
| 2 | latch until release | `ui50_pair_verify.js` | `./run.sh 2` | in `logs/` of the parent evidence dir, see `RESULT.md` §3 | Resume is two-step (Resume → Confirm); press → drivable **1606 ms**; after Resume with the stick untouched `/odom` **0.0000 m over 45 s**, `stop_state` back to `2 RUNNING`; drive while stopped refused with the reason on screen | **measured** |
| 3 | abort stops within its bound | `cancel_terminal_merged.py` (cancel path only) | `./run.sh 3` | `logs/cancel_terminal_merged.txt` | cancel is accepted (`return_code=0, cancelled_goals=1`) and stops the base, 0.47 m travelled; terminal status **5 ABORTED, not CANCELED** (openAMRobot/openamr-platform-sw#189) | **partial — no numeric abort bound** |
| 4 | stop after UI connection loss | `ui50_fault.js` + `live_reconnect.js` | `./run.sh 4` | `logs/fault_rosbridge.txt`, `live_reconnect.txt` | rosbridge killed mid-drive at 0.19 m/s: UI publishes nothing during the outage, every control disabled with a stated reason, unknown lock treated as stopped; **t+5 s after restore it reconnects by itself, no reload, still not drivable** | **measured** |
| 5 | stop after a node crash | — | — | — | — | **GAP — not run** |
| 6 | run-mode lock rejections | `public_goal_while_locked.py` | `./run.sh 6` | `logs/public_goal_while_locked.txt` | a `NavigateToPose` goal sent **directly on the public action** while Stop is engaged → `accepted=False`, refused rather than queued. This is the assumption mission control rests on | **measured** |

Check 1 also covers the command-arbitration path end to end: `/ui/cmd_vel` 62 msgs → `cmd_vel_joy`
239 → `cmd_vel_mux` 155 → `cmd_vel_gated` 181 → `cmd_vel_smoothed` 225 → `/cmd_vel` 197, 0.117 m of
travel, every motion source going through the arbiter.

## Gaps, with what would close them

**Check 5 — stop after a node crash (not run).** The fault run killed `rosbridge_websocket`, which is
a losing *transport*, not a losing *motion source*. The untested case is a producer dying while the
gate is healthy: hold the stick, then `kill -9` the node that publishes `/ui/cmd_vel` (or the relay),
and measure the time until `/cmd_vel` is zero. Expected mechanism is the mux/gate command timeout, not
the UI — which is exactly why it needs measuring rather than assuming:

```bash
# while a drive is active, from another shell
pkill -9 -f ui_cmd_vel_relay_node          # or the rosbridge node, not the whole launch
ros2 topic echo /cmd_vel --field linear.x  # until it reads 0.0, timestamped
```

**Check 3 — numeric abort bound (partial).** Cancel is known to stop the base, but no bound exists in
the form #88 asks for ("abort stops within its bound"). Needs: send a goal, wait until the base is
moving at steady speed, cancel, and record `t_rest − t_cancel` over several runs to get a distribution
rather than a single sample. The cancel path also has a reporting defect (#189: terminal status
`ABORTED` where `CANCELED` is expected) which does not affect the stopping behaviour.

**Not in scope here:** multi-step mission sequencing and Stop mid-mission. Those need waypoints loaded
from a map and a mission run; `waypoint_nav` uses `BasicNavigator` against the public action, which is
check 6's shape, but the sequencing itself is unmeasured.

## How to run

```bash
./run.sh <check-number>          # 1, 2, 3, 4 or 6
```

Prerequisites, all of which cost time to discover:

- the platform stack launched with the **nav-only** profile (`run_pr90_navonly.sh` in the author's
  workspace) — 30 nodes, one twist forwarder, one controller server, 0 deaths at start-up;
- `ros-jazzy-twist-mux` installed and `openamr_nav_msgs/msg/StopState` available, or the gate never
  appears and the run reads as "not deployed" rather than "dependency missing";
- the UI served on :5050 with rosbridge on :9090, **both supervised by the same launch** — killing
  rosbridge takes Flask with it, so a fault run that measures the page reloading is measuring the
  wrong thing;
- `CYCLONEDDS_URI` well-formed. A malformed `</CYCLONEDDS_URI>` closing tag makes every query return
  an empty graph while the stack is perfectly healthy;
- the UI's Resume is **two-step** (Resume → confirm dialog) and the first-run wizard is a full-screen
  overlay that silently swallows clicks.

## Per-commit results convention

Each run records, in `RESULT.md` of the dated evidence directory: the exact head SHAs, the merge
commit and tree SHAs, the environment block, the command, the log, and the numbers. A run on a
different head is a different record — do not extend a table across commits.

SHA-256 of every file in this directory is in `SHA256SUMS`.
