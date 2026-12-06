#!/usr/bin/env bash
# 1) Brings back the work that "claude --teleport" put aside (git stash, Dec 5 5:43 pm)
# 2) Saves everything as one git commit, before the UI redesign starts.
# Run from a terminal in the Savannah folder:   bash save-checkpoint.sh
set -e
cd "$(dirname "$0")"

ref=$(git stash list | grep -m1 "Teleport auto-stash" | cut -d: -f1 || true)
if [ -n "$ref" ]; then
  others=$(git status --porcelain | grep -vE " (save-checkpoint\.sh|HANDOFF\.md|handoff/)$" || true)
  if [ -n "$others" ]; then
    echo "✘ The folder has new changes since the stash, so I stopped (nothing was touched):"
    echo "$others"
    echo "Tell Claude and paste this message."
    exit 1
  fi
  git stash pop "$ref"
  echo "✔ Your work since Nov 17 is back"
else
  echo "✔ No Teleport stash found (already restored)"
fi

# Keep design-tool folders out of git (they are big and re-installable)
for p in ".claude/skills/" "skills-lock.json" ".hallmark/" ".taste-skill/"; do
  grep -qxF "$p" .gitignore 2>/dev/null || echo "$p" >> .gitignore
done

git add -A
if git diff --cached --quiet; then
  echo "✔ Nothing new to commit"
else
  git commit -q -F - <<'MSG'
Checkpoint before UI redesign

Calendar tab, Accounts screen, escrow checks from mortgage statements,
cash forecast updates, inbox and books fixes, design-skill installer and
UI upgrade handoff note. Saved as-is before the platform redesign starts.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01NowgDQaokcdd7ZckPnj2Ku
MSG
  echo "✔ Saved: $(git log -1 --oneline)"
fi
