#!/usr/bin/env bash
# Installs the 3 design skills into Savannah/.claude/skills (local to this project only).
# Run from a terminal in the Savannah folder:   bash install-design-skills.sh
# Safe to run again. It does not touch server/, web/, data/ or any setting.
set -e
cd "$(dirname "$0")"

ok()   { printf "  \033[32m✔\033[0m %s\n" "$1"; }
bad()  { printf "  \033[31m✘\033[0m %s\n" "$1"; }

echo "1/4  Checking tools"
if command -v node >/dev/null 2>&1; then
  major=$(node -p 'process.versions.node.split(".")[0]')
  if [ "$major" -ge 22 ]; then ok "Node $(node -v)"; else bad "Node $(node -v) is too old (need 22+). Install Node 22, then run this again."; exit 1; fi
else
  bad "Node is not installed. Install Node 22+ (https://nodejs.org), then run this again."; exit 1
fi
CHROME=""
for c in google-chrome google-chrome-stable chromium chromium-browser; do
  if command -v "$c" >/dev/null 2>&1; then CHROME=$(command -v "$c"); break; fi
done
if [ -n "$CHROME" ]; then ok "Chrome: $CHROME"; else bad "No Chrome/Chromium found (needed for screenshots). Try: sudo apt install chromium"; fi
if command -v ffmpeg >/dev/null 2>&1; then ok "ffmpeg"; else bad "ffmpeg missing (only Scroll-Craft video needs it). Try: sudo apt install ffmpeg"; fi

echo "2/4  Hallmark"
npx -y skills add nutlope/hallmark --agent claude-code
# puppeteer-core next to Hallmark's scripts, so 'sloplint.mjs --render' can take screenshots
npm install --silent --no-save --prefix .claude/skills/hallmark/scripts puppeteer-core >/dev/null && ok "puppeteer-core"

echo "3/4  Taste Skill"
npx -y skills add https://github.com/Leonxlnx/taste-skill --skill "design-taste-frontend" --agent claude-code

echo "4/4  Scroll-Craft"
tmp=$(mktemp -d)
git clone --depth 1 -q https://github.com/nateherkai/scroll-craft.git "$tmp/scroll-craft"
rm -rf .claude/skills/scroll-craft
mkdir -p .claude/skills
cp -r "$tmp/scroll-craft/plugins/nateherk-design/skills/scroll-craft" .claude/skills/scroll-craft
rm -rf "$tmp"
node .claude/skills/scroll-craft/scripts/doctor.mjs || true

echo
echo "Installed in .claude/skills:"
ls .claude/skills
