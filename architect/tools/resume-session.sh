#!/usr/bin/env bash
# Resume a paused worker session in its existing worktree, continuing its
# last conversation.
#   resume-session.sh <step-id> <slug> "<message to the session>"
# Attach with:  tmux attach -t elip-<step-id lowercase>
set -euo pipefail
STEP="$1"; SLUG="$2"; MSG="$3"
MODEL="${WORKER_MODEL:-opus}"
step_lc=$(echo "$STEP" | tr '[:upper:]' '[:lower:]')
WT="/home/anand/Dev/elip-yc-worktrees/${step_lc}-${SLUG}"
TMUX_NAME="elip-${step_lc}"
[ -d "$WT" ] || { echo "no worktree: $WT" >&2; exit 1; }
tmux has-session -t "$TMUX_NAME" 2>/dev/null && { echo "tmux session $TMUX_NAME already exists" >&2; exit 1; }
tmux new-session -d -s "$TMUX_NAME" -c "$WT" -x 200 -y 50 \
  "claude --continue --model $MODEL --permission-mode auto \
     --add-dir /home/anand/Dev/matchwise /home/anand/Libra/Libra-AI \
     -- \"$MSG\"; echo; echo '[session ended]'; exec bash"
for _ in $(seq 1 10); do
  sleep 2
  pane=$(tmux capture-pane -p -t "$TMUX_NAME" 2>/dev/null || true)
  if echo "$pane" | grep -q "❯ No, exit"; then
    tmux send-keys -t "$TMUX_NAME" Down; sleep 1; tmux send-keys -t "$TMUX_NAME" Enter
  fi
done
echo "resumed $STEP in $WT  tmux=$TMUX_NAME"
