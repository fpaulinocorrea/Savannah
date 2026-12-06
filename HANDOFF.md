# Savannah handoff: platform redesign (Dec 5, 2026)

For Felipe and for Claude Code. To continue in Claude Code, open Terminal here and run `claude`, then type:
> Read HANDOFF.md and do "Next steps" in order.

---

## Where things stand

| | Status |
|---|---|
| Your work since Nov 17 (calendar, accounts, escrow, forecast…) | ⚠️ In a git stash ("Teleport auto-stash", 5:43 pm). The folder shows the **Nov 17 version** until restored. **Don't restart Savannah before step 1.** |
| Commit before redesign | ⬜ Not done yet. `save-checkpoint.sh` does it. |
| Redesign, step 1 (colors, font, frame, "Your apps" page) | ✅ Built and tested, waiting in `handoff/ui-step1.patch`. Not applied. |
| Redesign proposal (approved) | ✅ https://claude.ai/artifact/WJ6USa2JpbZNNkRA7z5eAx |

## Next steps (in this order)

1. **Restore + commit.** `bash save-checkpoint.sh`
   Pops the Teleport stash, adds `.claude/skills/`, `skills-lock.json`, `.hallmark/`, `.taste-skill/` to `.gitignore`, commits everything as "Checkpoint before UI redesign". It stops without touching anything if the folder changed since the stash.
   Check: `git stash list` is empty and `git log -1` shows the checkpoint.
2. **Apply redesign step 1.** `git apply handoff/ui-step1.patch`
   (Made against the files in the stash, so apply it only after step 1.)
3. **Build.** `cd web && npm install && npm run build`
   npm install is needed once: the fonts changed (Geist replaces Bricolage + Instrument Sans).
4. **Look.** Refresh Savannah in the browser. No restart needed (only `web/dist` changes).
5. **Commit.** `git add -A && git commit -m "Redesign step 1: platform colors, Geist, new frame, Your apps page"`
6. Optional: `bash install-design-skills.sh` (Hallmark, Taste Skill, Scroll-Craft into `.claude/skills`, kept out of git).

## What redesign step 1 changes

- **Colors:** neutral platform base + one accent per app. Savannah green `#17694A`, Investments blue `#2F55C8` (later). Status: amber = needs you, green = done/money in, red = problem. Booking-site colors unchanged. Dark mode has its own values; every text/fill pair passes 4.5:1.
- **Font:** Geist everywhere, Geist Mono available (`--font-mono`), numbers tabular. Body 15px, 8 text sizes (was 19).
- **Frame:** top bar (All apps button, logo, "Savannah"), side menu Today · Inbox · Calendar · Books · Reports · Settings, tab bar on phones.
- **New page:** `/apps` "Your apps" (Savannah with live reply/review counts, Investments "In planning", slot for the next app).
- **Fixes from the audit:** 39 hard-coded colors → tokens, disabled buttons no longer just faded, no all-caps labels, no width animation, pressed state on buttons, focus ring, 4px spacing grid, corners 8/10/14 (pills only for filter chips). Hallmark lint: 60 FAIL + 268 REFLEX → 4 FAIL, all waived on purpose (date-range dashes, phone-only sticky header).
- **Words changed:** menu "Home" → "Today", "Guests" → "Inbox" (menu + page title); "No — on its own" → "No, on its own"; "Suggest — I OK each one" → "Suggest: I OK each one"; escrow legend dots → "matches / off. Top dot: escrow. Bottom dot: loan."
- **Not changed:** every route, link, form, button handler, API call, webhook and Hospitable/Plaid code. Only additions: `/apps` route and `pages/Apps.tsx`.
- Files: `web/index.html`, `web/package.json`, `web/package-lock.json`, `web/src/styles.css`, `App.tsx`, `main.tsx`, `components/Shell.tsx`, `components/EscrowCheck.tsx`, `pages/Accounts.tsx`, `pages/Guests.tsx`, `pages/Scheduled.tsx`, new `pages/Apps.tsx`.

## After step 1: the plan

| Step | Screen | Goal |
|---|---|---|
| 2 | Inbox | Channel filter chips (All / Airbnb / Vrbo / Direct website), tighter rows, calmer reply box |
| 3 | Books + Reports | Ledger table, money right-aligned in Geist Mono, Savannah's guesses in dashed amber |
| 4 | Today, Calendar, Accounts, Settings | Same system; Today loses the big tinted cards |
| 5 | Sign in | Matches the approved design (needs real accounts → cloud hosting, Build Plan phase 5) |
| Later | Direct website messages | New message source in the inbox; the design already has a "Direct website" channel |

Each step: Hallmark `sloplint --scope app` clean, `npm run build` passes, no wiring removed, commit before and after.

## Guardrails

- Don't break links, forms, API endpoints, webhooks or Hospitable sync.
- Don't invent financial figures, property counts or guest data.
- Inside the app use Hallmark app-scope rules only. Taste Skill's "software" rules are for marketing sites; Scroll-Craft only for a future public page.
- Keep the class-name rules from the Build Plan (`.timeline` = Guests; Calendar `.month-*`/`.tl-*`; Accounts `.acc-*`; escrow `.esc-*`).
- Felipe likes it simple and visual: short answers, pictures over paragraphs.
