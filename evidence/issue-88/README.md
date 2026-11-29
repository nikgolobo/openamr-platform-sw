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
| 3 | cancel/abort stops within its bound | `check3_abort_bound.py` | `./run.sh 3` | `logs/check3.json` | cancel at 0.127–0.179 m/s → at rest in **831 / 997 / 1063 ms**, travelling **0.024 / 0.037 / 0.028 m**; terminal status **CANCELED in 3 of 3** | **measured on a second head** (see below) — an *abort*-initiated stop is still not separately bounded |
| 4 | stop after UI connection loss | `ui50_fault.js` + `live_reconnect.js` | `./run.sh 4` | `logs/fault_rosbridge.txt`, `live_reconnect.txt` | rosbridge killed mid-drive at 0.19 m/s: UI publishes nothing during the outage, every control disabled with a stated reason, unknown lock treated as stopped; **t+5 s after restore it reconnects by itself, no reload, still not drivable** | **measured** |
| 5 | stop after a node crash | `check5_nodecrash.py` + `driver_joy.py` | `./run.sh 5` | `logs/check5_run3.json` | `/cmd_vel_joy` producer driving 0.15 m/s `kill -9`ed mid-drive: chain at zero **838 ms / 864 ms / 922 ms** after the kill across three runs, holding zero, **0.054 / 0.056 m** of extra travel | **measured on a second head** (see below) |
| 6 | run-mode lock rejections | `public_goal_while_locked.py` | `./run.sh 6` | `logs/public_goal_while_locked.txt` | a `NavigateToPose` goal sent **directly on the public action** while Stop is engaged → `accepted=False`, refused rather than queued. This is the assumption mission control rests on | **measured** |

Check 1 also covers the command-arbitration path end to end: `/ui/cmd_vel` 62 msgs → `cmd_vel_joy`
239 → `cmd_vel_mux` 155 → `cmd_vel_gated` 181 → `cmd_vel_smoothed` 225 → `/cmd_vel` 197, 0.117 m of
travel, every motion source going through the arbiter.

## The two runs that closed the gaps were made on a second head

Checks 1, 2, 4 and 6 were measured on the merged pair (`3aa17d2f` / `21e95b9e`). Checks 3 and 5 were
run later on the workspace that was available, platform **`c42a972`** (the `#164` merge), and have
**not** been re-run at `3aa17d2f`. That is a different head, not a nearby one: GitHub's compare of
`c42a972...3aa17d2f` reports `diverged`, 119 commits one way and 5 the other, merge base `69847ab7`.

So the numbers for 3 and 5 are evidence about *that* tree. They should be re-run at the release pin
before anyone quotes them as rc.1 behaviour — the mechanism they test (mux command timeout, nav2 stop)
is in the shared platform code, but "the same mechanism" is an argument, not a measurement.

**Observation worth flagging rather than filing:** in all three cancel runs the terminal status was
`CANCELED`. openAMRobot/openamr-platform-sw#189 recorded `ABORTED` at `3aa17d2f` through the proxy
path. Those are different heads, so this is not a contradiction and not a fix — it means the terminal
status must always be quoted with the head it was measured on, which is the same rule the rest of this
document follows.

## What is still not measured

**Abort-initiated stop.** Check 3 now bounds a *cancel*: 831–1063 ms to rest, 0.024–0.037 m. An
*abort* — the nav stack giving up, not the operator cancelling — arrives by a different path and can
occur at a different speed, so it needs its own runs: drive, let the progress checker fire near the
station, and measure from the ABORTED status to rest. That is the same shape as the check-3 harness
with the cancel replaced by waiting for the abort.

**Stop mid-mission.** `waypoint_nav` drives `BasicNavigator` against the public action, which check 6
covers for a single goal; sequencing and Stop between waypoints still needs a mission with waypoints
loaded from a map.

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
