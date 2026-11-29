#!/usr/bin/env bash
# Launch one worker session for one step.
#   launch-session.sh <step-id> <slug> <slot>
#   e.g. launch-session.sh P1-S2 jobs 2
# Creates branch + worktree, writes .env.session (own database and ports),
# and starts a Claude Code session in a detached tmux session.
# Attach with:  tmux attach -t elip-<step-id lowercase>
set -euo pipefail

STEP="$1"; SLUG="$2"; SLOT="${3:-0}"
# Worker sessions run on Opus (Anand, 2026-11-28). The orchestrator runs on Fable.
MODEL="${WORKER_MODEL:-opus}"
# Anand does not want Claude attribution in commits (2026-11-29).
NO_ATTR="Do not add any Co-Authored-By line, any Generated-with line, or any mention of Claude to commit messages or pull request text."
REPO=/home/anand/Dev/elip-yc
WT_ROOT=/home/anand/Dev/elip-yc-worktrees
step_lc=$(echo "$STEP" | tr '[:upper:]' '[:lower:]')
BRANCH="${step_lc}-${SLUG}"
WT="$WT_ROOT/$BRANCH"
TMUX_NAME="elip-${step_lc}"
PLAN=architect/elip-architec-decision
BRIEF="$PLAN/briefs/${STEP}.md"

[ -f "$REPO/$BRIEF" ] || { echo "no brief: $REPO/$BRIEF" >&2; exit 1; }
git -C "$REPO" diff --quiet && git -C "$REPO" diff --cached --quiet \
  || { echo "main has uncommitted changes; commit first" >&2; exit 1; }
tmux has-session -t "$TMUX_NAME" 2>/dev/null && { echo "tmux session $TMUX_NAME already exists" >&2; exit 1; }

mkdir -p "$WT_ROOT"
if [ ! -d "$WT" ]; then
  git -C "$REPO" worktree add -q -b "$BRANCH" "$WT" main
fi

# Each session gets its own database and ports so parallel sessions never collide.
cat > "$WT/.env.session" <<ENV
SESSION_STEP=$STEP
DB_NAME=elip_${step_lc//-/_}
API_PORT=$((8100 + SLOT))
WEB_PORT=$((3100 + SLOT))
ENV
# Shared secrets (OpenAI key and so on) live once in the main checkout.
[ -f "$REPO/.env" ] && ln -sf "$REPO/.env" "$WT/.env"

PROMPT="You are the worker session for step ${STEP} of the elip-yc project. Read CLAUDE.md, then read ${BRIEF} and execute it completely, start to finish, without asking the human anything. When every acceptance check passes, write ${PLAN}/reports/${STEP}.md, commit everything to your branch (${BRANCH}), and stop. ${NO_ATTR}"

tmux new-session -d -s "$TMUX_NAME" -c "$WT" -x 200 -y 50 \
  "claude --model $MODEL --permission-mode auto --name '${STEP} ${SLUG}' \
     --add-dir /home/anand/Dev/matchwise /home/anand/Libra/Libra-AI \
     -- \"$PROMPT\"; echo; echo '[session ended]'; exec bash"

# Trust prompts (one for the new folder, one per --add-dir) default to
# "No, exit". Answer "Yes" to each one as it appears.
for _ in $(seq 1 20); do
  sleep 2
  pane=$(tmux capture-pane -p -t "$TMUX_NAME" 2>/dev/null || true)
  if echo "$pane" | grep -q "❯ No, exit"; then
    tmux send-keys -t "$TMUX_NAME" Down
    sleep 1
    tmux send-keys -t "$TMUX_NAME" Enter
  fi
done

echo "launched $STEP  branch=$BRANCH  worktree=$WT  tmux=$TMUX_NAME"
