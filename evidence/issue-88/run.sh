#!/usr/bin/env bash
# Issue #88 checks — see README.md for the matrix, the recorded results and the gaps.
#
# Every check needs the pair this suite was measured on:
#   platform openamr-platform-sw  3aa17d2f  (merge 98654688, tree 8bfd32c3)
#   UI       openamrobot-ui       21e95b9e  (merge 8df8415e, tree 6f0785ea)
# and a running stack: ROS 2 graph + UI on :5050 + rosbridge on :9090.
#
# Usage: ./run.sh <1|2|3|4|6>
#   1  stop latency and distance  (ui50_stop_mid_drive.js, ui_path_verify.py)
#   2  latch until release        (ui50_pair_verify.js)
#   3  cancel/abort path          (cancel_terminal_merged.py)  -- no numeric bound yet, see README
#   4  stop after UI connection loss (ui50_fault.js, live_reconnect.js)
#   6  run-mode lock rejection    (public_goal_while_locked.py)
#   7  Stop mid-mission           (check7_mission_stop.py, NavigateThroughPoses + engage)
#   (5, stop after a node crash, is not implemented -- README says what it needs)

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
EVIDENCE="$HERE/../2026-11-22-ui50-platform90"   # harnesses and logs live here
UI_HOST="${UI_HOST:-127.0.0.1}"
UI_PORT="${UI_PORT:-5050}"
OUT="${OUT:-$HERE/logs}"

mkdir -p "$OUT"
stamp() { date -u +%Y%m%dT%H%M%SZ; }

require_graph() {
  local nodes
  nodes=$(ros2 node list 2>/dev/null | wc -l | tr -d ' ')
  if [ "$nodes" -lt 5 ]; then
    echo "ABORT: ${nodes} nodes visible. An empty or tiny graph is not evidence the stack is down;" >&2
    echo "       check CYCLONEDDS_URI and the launch before running a check." >&2
    exit 2
  fi
  echo "graph: ${nodes} nodes"
}

if [ "$#" -lt 1 ]; then
  echo "usage: ./run.sh <1|2|3|4|5|6|7>" >&2
  exit 2
fi

case "$1" in
  1)
    require_graph
    echo "== check 1: stop latency and distance" | tee "$OUT/check1_$(stamp).txt"
    echo "-- drive, then Stop at speed; capture every hop" | tee -a "$OUT/check1_$(stamp).txt"
    node "$EVIDENCE/ui50_stop_mid_drive.js" --host "$UI_HOST" --port "$UI_PORT" 2>&1 | tee -a "$OUT/check1_$(stamp).txt"
    python3 "$EVIDENCE/ui_path_verify.py" 2>&1 | tee -a "$OUT/check1_$(stamp).txt"
    ;;
  2)
    require_graph
    echo "NOTE: Resume is two-step — Resume, then confirm. Driving only the first button measures nothing." >&2
    node "$EVIDENCE/ui50_pair_verify.js" --host "$UI_HOST" --port "$UI_PORT" 2>&1 | tee "$OUT/check2_$(stamp).txt"
    ;;
  3)
    require_graph
    echo "NOTE: bounds a cancel, not an abort-initiated stop (README)." >&2
    python3 "$HERE/check3_abort_bound.py" "${RUNS:-3}" 2>&1 | tee "$OUT/check3_$(stamp).txt"
    ;;
  4)
    require_graph
    echo "NOTE: the UI launch supervises Flask and rosbridge; killing rosbridge also takes the page." >&2
    echo "      Measure the reconnect, not a page load." >&2
    node "$EVIDENCE/ui50_fault.js" --host "$UI_HOST" --port "$UI_PORT" 2>&1 | tee "$OUT/check4_$(stamp).txt"
    node "$EVIDENCE/live_reconnect.js" --host "$UI_HOST" --port "$UI_PORT" 2>&1 | tee -a "$OUT/check4_$(stamp).txt"
    ;;
  5)
    require_graph
    echo "NOTE: kills the producer node, not the transport. Needs the stop lock released first," >&2
    echo "      and refuses to sit in the goal-authority grace period (retry ~10 s after launch)." >&2
    DRIVE_SCRIPT="$HERE/driver_joy.py" python3 "$HERE/check5_nodecrash.py" 2>&1 | tee "$OUT/check5_$(stamp).txt"
    ;;
  7)
    require_graph
    echo "NOTE: needs the stop lock released; a mission goal is refused while it is engaged." >&2
    python3 "$HERE/check7_mission_stop.py" "${POSES:-3}" 2>&1 | tee "$OUT/check7_$(stamp).txt"
    ;;
  6)
    require_graph
    python3 "$EVIDENCE/public_goal_while_locked.py" 2>&1 | tee "$OUT/check6_$(stamp).txt"
    ;;
  *)
    echo "no such check: $1 (see README: 1, 2, 3, 4, 5, 6, 7)" >&2
    exit 2
    ;;
esac
