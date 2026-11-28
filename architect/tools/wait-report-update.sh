#!/usr/bin/env bash
# Block until a step's report changes on its branch (used after a session is
# sent back or woken for more work).
#   wait-report-update.sh <step-id> <slug>
set -uo pipefail
STEP="$1"; SLUG="$2"
step_lc=$(echo "$STEP" | tr '[:upper:]' '[:lower:]')
WT="/home/anand/Dev/elip-yc-worktrees/${step_lc}-${SLUG}"
R="architect/elip-architec-decision/reports/${STEP}.md"
old=$(git -C "$WT" rev-parse "HEAD:$R" 2>/dev/null || echo none)
while :; do
  new=$(git -C "$WT" rev-parse "HEAD:$R" 2>/dev/null || echo none)
  [ "$new" != "$old" ] && break
  tmux has-session -t "elip-${step_lc}" 2>/dev/null || { echo "session elip-${step_lc} is gone; report unchanged"; exit 2; }
  sleep 60
done
echo "REPORT UPDATED: $STEP"
