# Savannah UI upgrade: handoff for Claude Code

Paste into Claude Code (in this folder):
> Read UI-UPGRADE-HANDOFF.md and continue from "Next step".

## Done (Dec 5, 2026)
- Installer added: `bash install-design-skills.sh` puts Hallmark, Taste Skill (design-taste-frontend) and Scroll-Craft in `.claude/skills`.
- Audit of web/src with `sloplint --scope app` (code only, screens not yet rendered): 60 FAIL, 268 REFLEX, 59 WARN.
  - 39 colour literals outside tokens in styles.css (#fff, #3A2705, rgba shadows)
  - 7 disabled states done with opacity only; no :active states anywhere
  - 5 tracked all-caps labels: .date-block em, .sched-flow-label, .or-pill, .acc-group-head, .acc-kind-cap
  - .meter span animates width; .nav and .convo-head / report thead both sticky at top:0
  - Dark mode contrast: white on #4E9A76 = 3.4:1, white on #F0907F = 2.3:1
  - Sprawl: 19 font sizes, 10 radii, 45 hex values, 267 spacings off the 4px scale, body 17px
- Keep: gold = guests, green = money; chart + booking-site colours (see Build Plan); logo + horizon; Bricolage + Instrument Sans; plain-words copy; reduced-motion + print styles.

## Proposed system (waiting for Felipe's OK)
- Same hues, all as tokens; add --on-accent / --on-gold / --on-danger that flip to dark ink in dark mode.
- Instrument Sans everywhere, Bricolage for page titles only. Scale 12/13/15/17/20/24/28. Tabular numerals on money.
- Radius 6 / 10 / pill (chips only). 4px spacing. One panel recipe, tables before cards.
- Inside the app: Hallmark app-scope rules only. Taste Skill's "software" rules are for marketing sites; Scroll-Craft parked (no public page).

## Phases
0. Clean git commit; `sloplint --before --scope app --url http://localhost:5173/<route>` for /, /guests, /calendar, /books, /books/accounts, /reports, /settings.
1. Foundation: tokens + fix every FAIL. CSS only, no layout moves.
2. Guest inbox  3. Books + Reports  4. Calendar, Accounts, Settings, Home  5. Public page (only if wanted)
Each phase: `sloplint --kept` passes, `npm run build` passes, no API/webhook/Hospitable code touched.

## Next step
Felipe approves (or changes) the proposed system, then phase 0 + 1.
