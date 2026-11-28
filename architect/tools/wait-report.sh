#!/usr/bin/env bash
# Block until a step's report is committed on its branch, then print it.
#   wait-report.sh <step-id> <slug>
set -euo pipefail
STEP="$1"; SLUG="$2"
step_lc=$(echo "$STEP" | tr '[:upper:]' '[:lower:]')
WT="/home/anand/Dev/elip-yc-worktrees/${step_lc}-${SLUG}"
R="architect/elip-architec-decision/reports/${STEP}.md"
until git -C "$WT" cat-file -e "HEAD:$R" 2>/dev/null; do
  tmux has-session -t "elip-${step_lc}" 2>/dev/null || { echo "session elip-${step_lc} is gone and no report was committed"; exit 2; }
  sleep 60
done
echo "REPORT COMMITTED: $STEP"; git -C "$WT" log --oneline | head -5
