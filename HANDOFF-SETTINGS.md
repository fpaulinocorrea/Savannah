# Savannah handoff: Settings redesign + Properties → Messages (auto-messages)

Written Dec 5, 2026 for Claude Code, working in this folder. Felipe is a visual person: keep answers short, show pictures and tables, ask before big choices.

Read first: `HANDOFF.md` (design system + redesign plan), `Savannah/Savannah Build Plan.md` in the project docs if you can see them, and everything in `handoff/settings-messages/`.

---

## The goal in one picture

```
Settings
├── General        name, password, phone QR code, your data
├── Connections    Hospitable, Claude, Plaid, instant alerts (webhook)
└── Properties     ← NEW
    ├── Craftsman House
    │   ├── Messages   ← build FIRST: auto-messages for this home
    │   └── (later: Details, Cleaning, Books…)
    └── Cottage
        └── Messages
```

**Properties → [home] → Messages** = every automatic message for that home: what triggers it, the text with merge fields, on/off switch, auto-send or suggest, and a new **AI-written** kind.

---

## Step 0: Save a checkpoint

Commit everything as it is (`git add -A && git commit`) before touching any code. Commit again at the end of every phase.

## Step 1: Install / confirm the design tools

The skills are already in `.claude/skills` (`hallmark`, `design-taste-frontend`, `scroll-craft`). If any is missing, run `bash install-design-skills.sh`.
- Use **Hallmark, app scope** (`sloplint.mjs --scope app`) for every Settings and Properties screen.
- Taste Skill's "software" rules and Scroll-Craft are for marketing pages only. **Don't use them here.**
- Follow the approved design system in `HANDOFF.md` and `web/src/styles.css` (tokens, Geist, side menu, status colours). No new colours or fonts.

## Step 2: Audit before touching code

1. **Settings today:** read `web/src/pages/Settings.tsx`, `components/Connections.tsx` and the `/api/...` routes they call. List every section, form, button and endpoint.
2. **Scheduled messages today:** Savannah already has a message engine. Read `server/scheduled.py`, `web/src/pages/Scheduled.tsx` (route `/scheduled`) and how `sync.py`/`app.py` call `run_due()`. It already has:
   - timed triggers: x hours, or x days at a clock time, before/after check-in or check-out
   - conditions (open night before/after, 1-night gap), an early check-in hard rule (never on a same-day turnover)
   - homes filter, **Suggest / Auto-send** mode, **active** on/off, one send per rule × stay (`ScheduledSend.key`), preview, send/skip queue
   - merge fields in `{x}` or `%x%` style (`render()`)
   **Build on this engine. Don't make a second one.** The new Messages screen replaces `/scheduled`, and `/scheduled` should redirect to it.
3. **Hospitable side:** check `server/hospitable.py` and Hospitable's API docs (https://developer.hospitable.com) for: sending a message (already used), attachments/images in a sent message, reservation fields (platform, listing city, number of guests, smart-lock code if exposed), properties (name, address, city), and webhooks for reservation events (new, changed, cancelled). Write down what exists and what doesn't. **Don't guess.**
4. Run `/hallmark audit` on the current Settings screen.
5. **Show Felipe a short summary (table + screenshot)** before going on.

## Step 3: Triggers. Ask Felipe which to include

Hospitable's triggers (from Felipe's account and Hospitable's help center):

| Kind | Hospitable trigger | Savannah today |
|---|---|---|
| Event | New inquiry · New request to book · New pre-approval · Expired pre-approval · Inquiry/booking denied · New special offer | — |
| Event | **New reservation** · New cancellation · **New payment issue** | — |
| Event | Turnover complete (cleaning done, can offer early check-in) | — (early check-in offer exists as a timed rule) |
| Scheduled | **After a new reservation** (x minutes/hours) | — |
| Scheduled | **Before check-in** · **After check-in** · **Before check-out** · **After check-out** | ✅ |
| Scheduled | **On a given day of the week** (trash, landscaping) | — |
| Question | Reply when AI spots a question (AC, airport…) | Inbox already drafts replies |

Bold = Felipe uses it today (see `handoff/settings-messages/existing-messages.md`).

**Possibly missing triggers worth offering** (check each one is possible with the data Savannah has):
- Reservation **changed** (dates or guest count) → resend check-in info with the new dates
- **Cancellation** → kind note + "dates are open again" alert to Felipe
- **Long stay** midpoint check-in (stays ≥ N nights) and weekly reminders during long stays
- **Gap night / extend your stay** offer when the night after check-out is open (the gap conditions already exist)
- **Returning guest** (stayed before) → different welcome text
- **No reply** to check-in instructions after X hours → gentle nudge
- **Same-day turnover** → firm check-out reminder for the leaving guest
- **Direct website booking** (future channel) → same triggers, platform = Direct
- Weather or seasonal notes (snow day, farmers market season) → good fit for AI-written messages

👉 **Use AskUserQuestion** (multi-select) to ask which Hospitable triggers to include and which new ones to add. Also ask the 6 questions at the top of `existing-messages.md` (72 hours vs 4 days, which home gets trash, smart-lock code, photo attachment, rules with no text, %listing_city% / %platform%). Build only what he picks.

## Step 4: Propose the design (for approval, no code yet)

Show Felipe a visual mock-up (an HTML file opened in the browser, or screenshots) of:

1. **Settings** with a sub-menu: General · Connections · Properties.
2. **Properties list:** one card per home, from Hospitable (photo, name, how many messages are on).
3. **Home → Messages:** a table like Hospitable's, but calmer:

   | On/off | Name | When | Mode | Kind |
   |---|---|---|---|---|
   | toggle | Check-in instructions | 4 days before check-in | Auto-send | Template |
   | toggle | Restaurant tips | 3 h after check-in | Suggest | ✨ AI-written |

   Plus "Next 7 days" (what will go out, to whom, when) and "Waiting for your OK".
4. **Message editor:** trigger picker (plain words: "4 days before check-in at 4 PM"), text box with a **merge field picker** (click to insert `%guest_first_name%` etc.), live **preview with a real upcoming stay**, on/off, Suggest/Auto-send, "Also used by: Cottage" (copy to another home).

Wait for Felipe's OK on the mock-up before writing code.

## Step 5: Build in phases (commit after each)

**Phase A: Settings shell.** Sub-menu (General · Connections · Properties). Move the existing sections into place. Nothing removed; every form and endpoint still works.

**Phase B: Properties list + home page.** Homes from Hospitable's property list (already synced). A home page with tabs, only **Messages** filled in for now.

**Phase C: Messages per home (templates).**
- Extend `ScheduledRule` additively (new columns with defaults, migration safe for existing rows): trigger kinds Felipe chose (event, after-booking delay, weekly day + time), per-home scope (keep `homes_json`), `kind` = template | ai.
- New merge fields: the ones in Felipe's messages Savannah can't fill yet (`%check_in%`, `%check_out%`, `%listing_name%`, `%listing_city%`, `%platform%`). Plus **per-home custom fields** (address, parking, trash day, Wi-Fi…) so one message can work for both homes. Unknown field → show a warning in the editor, never send a raw `%code%`.
- Toggle on/off saves instantly. Show clearly what's on.
- `/scheduled` redirects here; the "waiting for your OK" queue keeps working.

**Phase D: Import Felipe's messages.** Read `handoff/settings-messages/existing-messages.md` and create one rule per message, for the right home(s), with the right trigger. Use Felipe's answers from Step 3. Copy the text **exactly**.
- ⚠️ **Import everything as OFF.** Hospitable is still sending these. If both are on, guests get every message twice.
- Add a **"Switch from Hospitable"** checklist per message: 1) preview it with a real stay, 2) turn the matching rule **off in Hospitable**, 3) turn it **on in Savannah**. Show "Hospitable may also send this" until Felipe ticks step 2.

**Phase E: ✨ AI-written messages.**
- New kind next to Template. Felipe writes **instructions** instead of fixed text, e.g. "Welcome them warmly, mention 2 restaurants that fit their group, remind them of quiet hours. Max 80 words."
- At send time, Claude writes the message from: the instructions, the stay details, the home's custom fields, the conversation so far, and Felipe's learned writing style (reply skills already in `server/drafting.py` / `reply_skills.py`).
- Hard rules, checked in code after writing: must stay under the length limit; any door code, address, time or date must come from merge fields, never made up; no promises (discounts, early check-in) unless the instructions allow them; same language as the guest.
- Settings per AI message: tone, max length, "must include" items, "never say" items.
- **New AI messages start in Suggest mode** (Felipe OKs each one) and show the generated text in the preview. Auto-send is Felipe's choice later.
- If Claude fails or a rule is broken → fall back to an optional template, or hold for Felipe's OK. Never send a half message.
- Keep every generated text in the send log.

## Guardrails (must hold after every phase)

- **Don't break** existing links, forms, API endpoints, webhooks, Hospitable sync, inbox replies, scheduled sends or bookkeeping. Run Hallmark `sloplint --before` and `--kept` on Settings, Messages and the Inbox; both must pass.
- **No double sends:** one send per rule × stay (keep the unique key), never to a cancelled stay, re-check conditions right before sending (like the early check-in rule does).
- **Nothing auto-sends while you build.** Test with preview / dry run only. New rules default to Suggest or off.
- **Don't invent** guest data, door codes, property facts, prices or financial numbers. Missing data → ask Felipe or show an empty field.
- Database changes are additive only; existing rules and send history stay.
- Keep the class-name rules (`.timeline` = Guests; Calendar `.month-*`/`.tl-*`; Accounts `.acc-*`; escrow `.esc-*`). Settings can use `.set-*`, messages `.msg-*`.
- `npm run build` passes; restart Savannah (`systemctl --user restart savannah`) only after telling Felipe, since server changes need it.
- Update `Savannah Build Plan` notes (or tell Felipe what to add) when a phase ships.

## Done means

- Settings has General · Connections · Properties, all old features still work.
- Each home has a Messages tab listing its auto-messages with on/off, trigger, mode and kind.
- Felipe's 7 messages are imported (off), with the switch-over checklist.
- AI-written messages work in Suggest mode with the hard rules above.
- Short visual summary for Felipe: what's on, what's off, what he still needs to switch off in Hospitable.

---

## Status (Dec 5, 2026, night build)

| Phase | State |
|---|---|
| A. Settings tabs (General · Connections · Properties) | ✅ shipped, old boxes unchanged |
| B. Properties list + home page | ✅ shipped (only the Messages tab is filled in) |
| C. Messages per home, grouped by event | ✅ shipped; `/scheduled` redirects here |
| D. Import of Felipe's messages | ✅ 10 imported, **all off**, with the switch-over checklist |
| E. AI-written messages | ✅ shipped; new ones start in Suggest; a "Weather and seasonal note" was added, off |

Found while building:
- **Door code:** Hospitable's API returns `smartlock_code: null` for every stay checked (past and upcoming), so check-in messages that use `%smartlock_code%` will always wait for Felipe's OK. Keep those two in Hospitable, or use a home field if the code never changes.
- **Photos:** sending supports `images`, but the photo needs a public https link; Savannah can't host it yet.
- **Weather:** there's no forecast source yet (Open-Meteo, free and keyless, would fit; needs Felipe's OK).
- Not possible through the API: payment issue, pre-approval / special offer / denied events.
- Database backup from before the restart: `data/savannah.db.before-messages-2026-12-05`.
