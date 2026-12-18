# Guest portal: sign in, your stays, billing, change and cancel

Plan written Dec 17, 2026, for Felipe to approve. After approval Claude Code builds and tests it on its own, with no check-ins, following this file.

**In one line:** guests sign in on southpearlstays.com with Google, or an email and password. There they see their stays, payments and invoices, book again, change dates or guests, cancel with the refund worked out for them, and pay or get refunds through Stripe. It all lands in Savannah's Inbox like today.

---

## 0. Decisions you approve with this plan

Each one has a default. Approving the plan approves the defaults. To change one, write next to it before you approve.

| # | Decision | Default |
|---|---|---|
| D1 | What the "user name" is | **The email address.** A separate user name is one more thing for guests to forget, and emails are needed for receipts anyway. |
| D2 | Which stays show in the portal | **Only stays booked on the website.** Airbnb and Vrbo guests manage those stays on Airbnb and Vrbo. Their emails are hidden relay addresses, so they can't be matched reliably anyway. |
| D3 | Cancellation refund (same as the site says now, and as Airbnb's Moderate policy works) | **5 days or more before check-in (3 pm Denver time):** full refund. **Less than 5 days, before check-in:** 50% of every night except the first, the whole cleaning fee, and the tax on what's refunded. **After check-in:** no self-serve cancel. The guest gets "Message Felipe" instead. |
| D4 | Changing dates | **Self-serve up to 5 days before check-in**, if the new nights are open and meet the minimum stay. Inside 5 days, **adding nights** stays self-serve, including during the stay. **Shortening** inside 5 days goes to Felipe as a request. **Switching homes** always goes to Felipe as a request. |
| D5 | Price of a changed stay | **Nights the guest keeps cost what they paid. New nights cost today's price.** Cleaning stays the same and tax is worked out again. If the new total is higher, the guest pays the difference on Stripe. If it's lower, the difference is refunded to their card right away. |
| D6 | Changing the number of guests | Self-serve, up to the home's limit (8 for the Craftsman, 2 for the Cottage). The price doesn't change. |
| D7 | Stripe's fee on refunds | **Felipe absorbs it.** Stripe keeps its fee on a refunded payment, and guests get back exactly what the policy says. |
| D8 | Invoices | **Savannah makes its own invoices:** numbered SP-2026-0001 and up, with a printable page and "Save as PDF". Guests also get Stripe's receipt link for each payment. Stripe Invoicing is not used. It charges extra per invoice and doesn't fit refunds after a stay. |
| D9 | What an invoice shows as the seller | "South Pearl", Felipe's name, "Englewood, Colorado" and the STR registration number. An optional business name and mailing address can be set in Settings → Website. **No street number** unless you type one there. |
| D10 | Door code, wifi and street address in the portal | **Not shown,** same rule as the public site. Felipe still sends check-in details by text. |
| D11 | Felipe cancelling from Savannah | A **"Cancel and refund in full"** button on the website-booking card in the Inbox. A host cancellation always refunds 100%. Cancelling in Hospitable alone doesn't move money. |
| D12 | Going live | When everything passes: **merge to main, restart Savannah, and the portal is live.** The Google button stays hidden until you add its keys (§ 9). Until then, email and password work. |
| D13 | One real Hospitable test | **No.** Hospitable's documented fields are used and every call is tested against a stand-in. The first real date change is a guest's. If Hospitable refuses it, the stay keeps its old dates, the money is put back automatically, and you get a note in the Inbox. If you want a real test instead (a manual reservation a year out that is changed, then cancelled), say yes here. |
| D14 | Apple sign-in | **Not in this phase** (Dec 17, 2026: Felipe chose not to pay for Apple's developer program). Google or email and password only. The sign-in code is written so Apple can be added later without changing accounts. |

---

## 1. What exists today (and what this builds on)

- **Site:** `site/` is plain HTML, CSS and JS with no build step. The design is Hallmark, theme **Dusk**: dark slate, smoked glass, periwinkle and apricot, Wix Madefor. Styles live in `tokens.css`, `base.css` and `site.css`. The private conversation page is `conversation.html/.css/.js`.
- **Backend:** `server/site_api.py`.
  - **Data:** a `SiteRequest` row per question or booking, with the private-link `token`.
  - **Calendar and prices:** live calendar and prices from Hospitable, with `_quote()` and `_held()`.
  - **Payment:** Stripe Checkout through REST (`_stripe`, `_checkout`), plus `settle()` and a `watcher()` that checks every 2 minutes for finished payments.
  - **Reservations:** a paid booking becomes a Hospitable manual reservation through `create_reservation`, and only the nights are blocked if Hospitable refuses.
  - **Inbox:** `_land()` writes the conversation into Savannah's Inbox.
- **Email:** `server/mailer.py` sends through Resend from the verified domain southpearlstays.com.
- **Owner login:** `server/auth.py` handles Felipe's own login (scrypt and a cookie). Guest accounts are kept completely apart from it.
- **Hospitable (checked Dec 17, 2026 in the official docs, "Updating Reservations"):**
  - Savannah's personal token (PAT) may **fully update manual bookings**, with `PUT /v2/reservations/{uuid}`.
  - Required fields: `check_in`, `check_out`, `guests.adults`, `guest.first_name/last_name/email`, `language`, `financials.accommodation` (cents).
  - Unavailable dates return **400** with the dates that are taken.
  - For a PAT, Hospitable **ignores minimum stays and lets dates go over manually blocked nights.** So Savannah must check availability and minimum stays itself, as `_quote()` already does.
  - Cancel is `POST /reservations/{id}/cancel`, which already exists in `hospitable.py`.
- **Tests:** none in the repo yet. This phase adds the first ones.

---

## 2. Guest journeys

1. **New guest books, then makes an account.** They book on the home page as today. On the "You're booked" page they see "Keep this stay in an account". One tap on Google, or setting a password, makes the account, and the stay is attached to it.
2. **Returning guest.** "Sign in" sits in the nav pill. They land on **Your stays**, and "Book again" on a past stay opens the planner with that home picked and their details filled in.
3. **Signed-in guest books.** The booking sheet skips name, phone and email ("Booking as Ana Ruiz · not you?"). The stay shows up in Your stays the moment it's paid.
4. **Change dates.** On the stay page, "Change dates" opens the nights strip with their stay in periwinkle. They pick new nights, and the apricot strip at the foot says "$214 more" or "$120 back to your card". One button confirms it, through Stripe if there's more to pay.
5. **Cancel.** On the stay page, "Cancel this stay" shows exactly what comes back, and why ("Free cancellation ended Mar 9. You get back $474.51"), and asks once. The money is refunded right away and an email follows.
6. **Billing.** Every payment and refund, with its receipt, each stay's invoice (printable), and the cards Stripe saved, which the guest can remove.
7. **Felipe** sees every account action as a note in that guest's Inbox conversation ("Ana changed her dates to Mar 14–18: $214 more, paid. Hospitable updated.").

---

## 3. Design (Hallmark, extending Dusk; no restyle)

**Hallmark · v2.0.0 · app screen**

- **Screen** · the guest portal, a few app screens inside the existing site: sign in, Your stays, a stay, change, cancel, billing, invoice, your details. States on every data region: loading (a skeleton in the shape of the rows), empty, error, full.
- **Theme** · Dusk, inherited from `site/tokens.css` (no new tokens except where noted). Periwinkle means done, on, yours or confirmed. Apricot means open, waiting or owed. Neither is ever a large fill.
- **Chrome** · the site's own floating pill nav. Signed out, it gains a "Sign in" link. Signed in, it reads **wordmark · Your stays · Billing · Your details · [Book] · initial avatar** (the avatar menu: Sign out). There's no sidebar: only 4 places to go. Under 52rem the links fold into the avatar menu, as the site's links already hide.
- **Signature** · **your stay on the strip of nights.** The priced-bar strip from the home page, which is the site's own signature, shows the guest's booked nights in periwinkle. Changing dates happens on that same strip, and the difference sits in the apricot foot strip with its one action. It's the same control they booked with, so it feels like the same place.
- **Surfaces** · the sign-in card is smoked glass over the Red Rocks photo, so it reads as the home page's hero, dimmed. The portal pages are slate (`--color-paper`) with the conversation page's soft periwinkle glow. Stay rows and panels are glass. **The invoice is a bone well** (`--color-well`, `--color-card`), the "hand-off in a well" from Dusk's Range. It's the one light surface, and it prints well.
- **Type** · the site's faces only. App scale for portal UI (heads at `--text-title`/`--text-2xl`, never display sizes, except the stay page title at `--text-display-s` like the conversation page). Money uses `tabular-nums` with cents in `--color-muted`, as on the site.
- **Controls** · the site's one periwinkle pill (`.btn`), a ghost pill (`.btn--ghost`), `.icon-btn`, `.field`, and tabs as a ruled list with a dot. Destructive actions are a ghost pill with the error colour on the text only, and they always confirm once.
- **Provider button** · "Continue with Google" follows Google's own button rules (the standard G mark on white or dark). It is the only logo, it is required by Google, and it comes as inline SVG.
- **Motion** · state only: `--dur-micro`/`--dur-short`, panes cross-fade, the strip's bars grow once. With `prefers-reduced-motion`, everything is still.
- **Words** · Felipe's voice, short and plain: "Your stays", "Change dates", "Cancel this stay", "You get back $474.51", "Paid", "Refunded", "Waiting for Felipe". No jargon ("reservation modification", "PaymentIntent"), no eyebrows, no tracked capitals.

### Screens (wireframes)

**Sign in** (`/signin`; `/signin?new=1` opens "Make an account")
```
 [ South Pearl ]                                     (Red Rocks photo, dimmed)
              ┌─────────────── glass ───────────────┐
              │ Sign in to see your stays            │
              │ [  Continue with Google  ]           │
              │ ─────────── or ───────────           │
              │ Email     [                    ]     │
              │ Password  [                    ] 👁  │
              │ [ Sign in ]          Forgot password │
              │ New here? Make an account            │
              └──────────────────────────────────────┘
```
"Make an account" adds first name, last name, phone, and a password of at least 10 characters with a show toggle. Next comes "Check your email", with a 6-digit code and a link that both work. Errors say what to do ("That email and password don't match. Try again or reset your password."), and they never reveal whether an email has an account.

**Your stays** (`/account`)
```
 nav pill:  South Pearl   Your stays · Billing · Your details   [Book]  (A)

 Your stays, Ana.
 ┌ glass ──────────────────────────────────────────────────────────────┐
 │ (photo) The Craftsman House   Mar 14 to 18 · 4 nights   ✓ Confirmed  $1,204.51 │
 │ (photo) The Cottage           Jun 2 to 5 · 3 nights     ◷ Change waiting for payment  $612.00 │
 │▌apricot strip: Your change to Jun 2–6 is held until 4:35 pm.   [Pay $96] │
 └─────────────────────────────────────────────────────────────────────┘
 Past and cancelled                                   (ruled list, muted)
   The Cottage   Oct 3 to 6, 2026   Stayed        [Book again]
```
Empty: "No stays yet. Your nights show up here once you book." [Pick your nights]. If they booked with another email: "Booked with another email? Add it" opens a verify-by-code flow.

**A stay** (`/account/stays/{id}`): the conversation page grown up. On the left, the facts in a ruled list (home, arrive, leave, guests, total, paid, refunded, status, confirmation code) and the actions (Change dates · Change guests · Cancel this stay · Invoice). On the right, the glass chat with Felipe (the same thread as the private link). On phones they stack, actions first.

**Change dates** (`/account/stays/{id}/change`, state in the URL)
```
 Change your dates
 [ the nights strip, your current nights outlined in periwinkle; pick new ones ]
 ┌ apricot foot ──────────────────────────────────────────────┐
 │ Mar 14 to 19, 5 nights. Was $1,204.51, now $1,418.93.      │
 │ $214.42 more.                          [ Pay $214.42 ]     │
 └────────────────────────────────────────────────────────────┘
 How it's worked out ▸ (disclosure: kept nights at what you paid, new night at today's price, cleaning, tax)
```
When it's lower, the button reads "Change and get $120.00 back". When it's the same, "Change dates". When the change can't be self-serve (D4), the screen says why and offers "Ask Felipe", which sends a pre-written request into the conversation.

**Cancel** (`/account/stays/{id}/cancel`): one panel, no modal.
```
 Cancel your stay at The Craftsman House, Mar 14 to 18?
 Free cancellation ended Mar 9 at 3 pm.
   Nights 2 to 4, half back        $225.00
   Cleaning                        $200.00
   Tax on those                     $49.51
   You get back                    $474.51   to Visa ending 4242, in 5 to 10 days
 [ Keep my stay ]   [ Cancel and refund $474.51 ]
```

**Billing** (`/account/billing`): a ruled table of payments and refunds (date, stay, what, amount, receipt). Below it, invoices (one per stay: number, stay, total, [Open]) and saved cards (brand ending 4242, expiry, [Remove]). Under "Invoice details", an optional name, company and address printed on invoices.

**Invoice** (`/account/invoices/{number}`): a bone well holding one white card: seller, bill-to, invoice number, date, stay, lines (each night's price, cleaning, tax %), payments, refunds, balance. [Print or save as PDF] uses print CSS that drops the nav and prints the card in black on white.

**Your details** (`/account/profile`): name, phone and email (a changed email has to be verified). Ways to sign in: Google ✓ connected [Disconnect], Password [Set or change]. A guest can't remove their last way in. [Sign out everywhere]. [Delete my account]: this unlinks and erases personal details but keeps booking and payment records for taxes, and it says so.

**Home page and conversation page** (small additions only): "Sign in" or the avatar in the nav pill. The booking sheet is filled in when signed in. The "You're booked" page offers "Keep this stay in an account".

---

## 4. Data model (SQLModel, new tables + a few columns)

New tables are made by `init_db()`. New columns on `SiteRequest` come from `_add_missing_columns()`, the way this project already migrates.

- **GuestAccount**
  - Identity: `id`, `email` (lowercase, unique), `email_verified_at`, `first_name`, `last_name`, `phone`.
  - Sign-in methods: `password_hash` (nullable, the scrypt from `auth.hash_password`), `google_sub` (unique, nullable).
  - Billing: `stripe_customer`, `bill_name`, `bill_company`, `bill_address`.
  - Timestamps: `created_at`, `last_seen_at`, `deleted_at`.
- **GuestEmail**: extra verified emails on an account (a booking made with another address).
- **GuestSession**: `token_hash` (sha256, primary key), `account_id`, `created_at`, `expires_at` (30 days, sliding), `user_agent`. The cookie holds the raw token and the database only holds its hash.
- **GuestCode**: one-time codes and links for verify email, reset password and add email. Fields: `hash`, `account_id`, `purpose`, `expires_at` (30 min), `used_at`, `tries`.
- **StayPayment**: the money ledger for a stay.
  - Fields: `id`, `request_id`, `kind` (charge or refund), `amount_cents`, `stripe_id` (checkout session, payment intent or refund id), `receipt_url`, `status`, `reason` (booking, change or cancel), `created_at`.
  - Existing paid bookings get one charge row, back-filled from Stripe.
- **StayChange**: the history and pending changes.
  - Fields: `id`, `request_id`, `from_arrival`, `from_departure`, `from_guests`, `to_arrival`, `to_departure`, `to_guests`, `old_total`, `new_total`, `delta_cents`, `breakdown`, `stripe_session`, `status` (pending_payment, applied, failed or expired), `error`, `created_at`.
- **SiteRequest gains** `account_id`, `invoice_number`, `paid_cents`, `refunded_cents`, `cancelled_at`, `cancelled_by` (guest or host), and the status `cancelled`. The quote `breakdown` keeps the per-night prices, which D5 needs.

Linking stays to accounts:
1. Booked while signed in.
2. Any booking whose email matches a **verified** email of the account, attached automatically at sign-in.
3. Opening a private conversation link while signed in offers "Add this stay to your account".

---

## 5. Server

**New files**
- `server/guest_accounts.py`: accounts, sessions, passwords, codes, rate limits and the cookie.
- `server/oidc.py`: Google sign-in (OpenID Connect, written generally so another provider can be added later).
- `server/guest_portal.py`: stays, change, cancel, billing and invoices.
- `server/stay_money.py`: the refund policy, change pricing, and Stripe helpers moved out of `site_api.py`.

**Changed:** `site_api.py`, `hospitable.py`, `hooks.py`, `app.py`, `mailer.py`.

### Routes
All are under `/site/...`, so on southpearlstays.com they're served at the root, as today. Every portal API answers `Cache-Control: no-store`.

| Route | What |
|---|---|
| `GET /signin`, `/account`, `/account/*` | pages (`signin.html`, `account.html`, a small client-side router) |
| `POST /site/api/auth/signup` · `signin` · `signout` · `verify` · `resend` · `forgot` · `reset` | email and password |
| `GET /site/auth/google/start` → `GET /site/auth/google/callback` | Google OpenID Connect (code flow, PKCE, state, nonce) |
| `GET /site/api/me` · `PATCH /site/api/me` · `DELETE /site/api/me` | profile, delete account |
| `POST /site/api/me/emails` (+ verify) · `DELETE /site/api/me/providers/{p}` | add an email; disconnect Google |
| `GET /site/api/stays` · `GET /site/api/stays/{id}` | list; one stay with its conversation |
| `POST /site/api/stays/{id}/messages` | write to Felipe from the stay page |
| `POST /site/api/stays/{id}/change/quote` · `POST /site/api/stays/{id}/change` | price a change; do it, returning a Stripe URL when there's more to pay |
| `GET /site/api/stays/{id}/cancel/quote` · `POST /site/api/stays/{id}/cancel` | the refund preview; cancel |
| `POST /site/api/stays/{id}/claim` | attach a stay through its private-link token |
| `GET /site/api/billing` · `DELETE /site/api/billing/cards/{pm}` · `PATCH /site/api/billing/details` | ledger, invoices, cards |
| `GET /site/api/invoices/{number}` | one invoice |
| `POST /api/site/booking/{id}/cancel` (Savannah, owner login) | D11: Felipe cancels with a full refund |
| `/api/site` (existing, extended) | Settings: Google keys, invoice details, guest account list |

### Change, step by step (`stay_money.change`)
1. **Lock and check.** Take a per-stay lock and refuse if the stay has a change waiting.
2. **Re-check the calendar.** Read Hospitable's calendar fresh. The guest's **own nights count as open.** Hospitable marks them taken, so the server adds them back by matching the stay's own dates.
3. **Apply the rules.** Run the D4 rules and `_quote`'s checks (minimum stay, check-in or check-out closed, capacity, 60-night limit), then price with D5.
4. **If the guest owes more:**
   - Create a `StayChange` (pending_payment) and hold the new nights for 35 minutes, so `_held()` counts pending changes.
   - Send the guest to Stripe Checkout for the difference, on the same Stripe customer.
   - When it's paid (`settle()` or the watcher), `PUT /reservations/{uuid}` with the full body, and mark the change applied.
   - **If Hospitable refuses**, refund the difference automatically, keep the old dates, and mark the change failed. Notes go to the guest and to the Inbox.
5. **If the price is lower or the same:** `PUT` first. Only after Hospitable accepts, refund the difference (Stripe idempotency key = change id).
6. **Clean up:** update the `SiteRequest` (dates, breakdown, totals), clear the calendar cache, add an Inbox note through `_land()`, and email the guest.
7. **Stays with no Hospitable reservation** (`blocked == "ok"`): first try to create the reservation. If that still fails, open the old nights and close the new ones with `PUT /properties/{id}/calendar`, and tell Felipe.

### Cancel, step by step
1. **Work out the refund.** The policy engine (D3) uses the Denver time zone and a 3 pm check-in. Refunds go back across the stay's charges, newest first.
2. **Refund first.** Stripe refund(s) with idempotency keys. Then mark the stay `cancelled`.
3. **Then Hospitable.** `POST /reservations/{id}/cancel`. If Hospitable fails, the nights **stay closed** (the safe side) and the Inbox gets "Cancel this in Hospitable: it wouldn't take it from Savannah". The watcher retries every 10 minutes.
4. **Wrap up.** Email the guest, add an Inbox note, and clear the calendar cache.
5. **Requested stays** (never charged) just cancel, with no refund step.

### Changes made in Hospitable
When `hooks.py` receives a reservation change or cancel for a website stay's `hospitable_id`, it refreshes that `SiteRequest`'s dates and status, and adds an Inbox note: "Dates changed in Hospitable. The price wasn't adjusted; refund or charge from Stripe if needed." The portal always shows the true dates.

### Emails (through `mailer.page`, same look as today)
- Verify your email (code + link)
- Reset your password
- **Booking confirmed** (new: today there is none for bookings)
- Dates changed
- Stay cancelled, with the refund amount and timing
- Felipe replied (the existing one, now linking to the stay page when the guest has an account)

---

## 6. Security (built in, then checked by `/security-review`)

- **Accounts are apart from Savannah.** Guest sessions use their own cookie, `sp_guest`. The website host still only reaches `/site/*` (`only_the_website`), and no guest route touches an owner route or the reverse.
- **Session cookie:** `sp_guest` is HttpOnly, Secure (on the public host) and SameSite=Lax, Path `/`. Only its hash is stored. A new token is issued on sign-in, and old ones are dropped on sign-out and on password change.
- **CSRF:** every state-changing request needs a matching `Origin` (the site host) and a JSON body. There are no form posts. Google's callback is a plain GET checked by `state`, kept in a short-lived cookie.
- **Google sign-in:**
  - The flow uses PKCE, `state` and `nonce`.
  - Every ID token is checked for its signature against the provider's published keys (cached), `iss`, `aud`, `exp` and `nonce`.
  - Google requires `email_verified`.
  - New dependency: `pyjwt[crypto]`.
- **Passwords:** scrypt (as for the owner) and at least 10 characters.
  - Sign-in is limited to 10 tries per 10 minutes per IP and per email, with the existing slow-down after a wrong password.
  - "Forgot password" and sign-up never say whether an email exists.
  - Codes expire in 30 minutes and allow 5 tries.
- **Every stay, invoice and payment is checked against the signed-in account,** so no guest can read another guest's records. Tests try exactly that.
- **Amounts are only ever computed on the server.** The browser sends dates and a guest count, never prices.
- **Money is safe to retry.** Every Stripe call that moves money has an idempotency key, each stay has a lock and a status machine, and the order of steps always leaves either the money or the nights on the safe side.
- **No secrets in the browser or in git.** Google, Stripe and Resend keys live in Savannah's settings database, as today. Claude never types keys: you paste them (§ 9).
- **Delete account** erases personal fields, sessions and codes, and keeps anonymous booking and payment rows for tax records.

---

## 7. Front-end files

New:
- `site/signin.html` + `site/account.html`: the sign-in page and the portal shell (one page, a small router with real URLs that work on refresh).
- `site/account.css`: Hallmark stamp, `shape: app screen`, theme Dusk. It imports `site.css` so every control is the same.
- `site/account.js`: the stays, stay, change, cancel, billing and profile views.
- `site/privacy.html`: a short, plain privacy page (what's kept: name, email, phone, stays and payments; who sees it: Felipe, Stripe, Hospitable, Google for sign-in; how to delete your account). Google's consent screen links to it, and the footer gets a Privacy link.
- `site/strip.js`: **the nights strip moved out of `site.js` into a shared module** used by the home page and the change screen. The home page must behave exactly as before.

Changed:
- `index.html`, `site.js`: nav sign-in or avatar; booking sheet filled in when signed in.
- `conversation.*`: "Keep this stay in an account".
- `?v=` bumped on every changed CSS and JS link, because of Cloudflare's 4-hour cache.

Savannah's own app (`web/src/pages/Settings.tsx`, Inbox booking card):
- **Settings → Website** gets a "Guest sign-in" card: Google Client ID and secret, with a status chip ("Not set up" or "Working") and the exact redirect address to copy into Google.
- It also gets "Invoice details" (business name, mailing address) and a "Guest accounts" list (name, email, ways in, stays).
- The Inbox website-booking card gets "Cancel and refund in full" (D11) and shows "Changed" or "Cancelled".
- Then `npm --prefix web run build`.

---

## 8. Build order (milestones, each one committed when its tests pass)

Work on branch `guest-portal`. After each milestone: run its tests, the full test suite, and `sloplint` on any changed site page, then commit.

| M | What | Done when |
|---|---|---|
| 0 | **Groundwork.** Add `pytest` and `pytest-asyncio` (dev) and `pyjwt[crypto]`. Build stand-in servers for Hospitable, Stripe, Resend and Google in `tests/fakes/`. Add environment overrides for each base URL (`HOSPITABLE_BASE_URL` already exists). Add a test instance launcher (§ 10). Move the strip into `strip.js`. | Existing booking and message flows pass against the fakes; the home page looks identical before and after (screenshot compare). |
| 1 | **Email and password accounts:** sign-up, verify, sign-in, sign-out, forgot and reset, sessions, rate limits, CSRF. Sign-in page. Nav entry. Your details page. Privacy page. | Auth tests, including the abuse cases, pass. Sign-in renders at 375, 768, 1280 and 1920. |
| 2 | **Google** through `oidc.py`; account linking by verified email; connect and disconnect; the Settings card in Savannah. | Fake-provider tests pass (good tokens, wrong `aud`, expired, bad signature, replayed nonce). Buttons are hidden while unconfigured. |
| 3 | **Your stays and the stay page:** linking rules, claim by link, conversation on the stay page, back-fill `StayPayment` for existing paid bookings. | No guest can see another guest's stays (tested); all four states are drawn. |
| 4 | **Billing:** Stripe customer per account (new bookings), ledger, receipts, invoices with numbers, print view, saved cards, invoice details. | Invoice totals match the ledger in every test; the print preview is clean. |
| 5 | **Change dates and guests** (D4, D5), holds, Stripe difference or refund, Hospitable `PUT`, rollback paths, emails, Inbox notes. | The change test matrix (§ 10) passes, including every failure path. |
| 6 | **Cancel** (D3), refund engine, Hospitable cancel and retry, emails, notes; Felipe's full-refund cancel (D11); Hospitable webhook refresh. | The policy table tests pass at the edges (exactly 5 days, 1 minute before check-in, after check-in). |
| 7 | **Booking while signed in:** filled-in sheet, attach to account, "Keep this stay in an account", booking confirmation email. | The guest-without-account flow is unchanged; the signed-in flow attaches the stay. |
| 8 | **Finish.** Hallmark sweep, `/security-review`, `/code-review` (high), accessibility pass, regression, merge, deploy (§ 11). | Everything in § 12 is true. |

---

## 9. What only Felipe can do: Google sign-in (free, about 15 minutes). Not needed for launch.

**Status, Dec 17, 2026: steps 1 to 7 are done** (Google Cloud project "South Pearl", ID `hybrid-lore-518103-m1`; client "South Pearl website", Web application; app In production). Felipe holds the Client ID and secret. Only step 8 is left, after the build ships.

Without this, the portal launches with email and password, and the Google button appears by itself once the keys are saved. Claude can't do this step, because it creates a Google developer project and keys under your account.

1. Go to console.cloud.google.com, signed in with the Google account that should own this. Create a project named "South Pearl".
2. Open **Google Auth Platform** (in the menu, or search "OAuth consent screen") and click **Get started**:
   - App name: South Pearl. User support email: yours.
   - Audience: **External**.
   - Contact email: yours. Agree, then Create.
3. **Branding:**
   - Add `southpearlstays.com` under Authorized domains.
   - Home page: `https://southpearlstays.com`. Privacy policy: `https://southpearlstays.com/privacy`, a page this phase adds.
   - **Skip the logo.** A logo sends the app to Google's review; without one, sign-in works right away.
4. **Data access:** add nothing. Savannah asks only for name, email and profile picture, Google's basic sign-in, which needs no review.
5. **Clients → Create client:**
   - Type **Web application**, name "South Pearl website".
   - Authorized redirect URI: `https://southpearlstays.com/auth/google/callback`. Leave JavaScript origins empty.
   - Create.
6. **Copy the Client secret now, or download the JSON.** Google shows the secret only once. Keep it somewhere safe, like your password manager. Don't send it in chat.
7. **Audience → Publish app**, so it reads "In production". While it says "Testing", only the test users you list can sign in.
8. After the build ships, paste the Client ID and secret into Savannah → Settings → Website → Guest sign-in. The chip turns "Working" and the button shows on the site.

## 10. Testing (all automatic, never touching real money, real calendars or real guests)

**Isolation:**
- Tests and the test instance run with `SAVANNAH_DATA` set to a scratch folder (a fresh database) and every outside service pointed at local stand-ins on 127.0.0.1.
- The launcher **refuses to start** if any base URL isn't local, or if the Stripe key isn't a fake.
- The real Savannah on :8800, the real Hospitable calendar, Stripe and Resend are never called by tests.

**Unit and API tests (`pytest`):**
- Refund policy table: ≥5 days, exactly 5 days, 4 days 23 h, the day before, 1 minute before check-in, after check-in; one night; a 60-night stay; stays with earlier changes and several charges. Includes the worked example: 4 nights at $150, cleaning $200, tax 11.65%, cancelled 3 days before → $474.51 back.
- Change pricing: longer, shorter, shifted, same total, kept nights at paid prices, new nights at today's prices, min stay, closed check-in, capacity, the guest's own nights counted as open, holds during payment.
- **Failure paths:**
  - Stripe errors when creating a payment or refund.
  - Hospitable returns 400 (dates taken), 403 or 5xx on `PUT` and on cancel.
  - Double-clicks and two tabs at once (the lock), the watcher settling a change, an expired change payment releasing its hold.
- Auth: sign-up, verify, wrong code ×5, reset, session expiry, sign-out everywhere, the rate limits, CSRF (wrong `Origin` refused), the Google state cookie, linking by verified email only, and that an unverified email never attaches stays.
- **Access:** guest A asking for guest B's stay, invoice, card or claim gets 404 on every route.
- Invoices: numbering is unique and increasing; totals = charges − refunds; the bill-to details print.
- Existing behaviour: guest booking without an account, the message form, the private link page, and Felipe's reply from Savannah reaching the page and the email (to the fake Resend).

**End to end in the browser:**
- Launch a test instance on :8899 with stand-ins on :8898, then drive it with Claude's built-in browser.
- Steps:
  1. Make an account and verify it (code read from the fake mailbox).
  2. Book while signed in (fake Stripe Checkout page → paid).
  3. See the stay, then change dates longer (pay the difference), shorter (refund), and to taken nights (refused).
  4. Change guests.
  5. Cancel inside and outside 5 days.
  6. Open billing and print the invoice.
  7. Sign in with fake Google, then connect and disconnect.
  8. Delete the account.
- Screenshots at 375, 768, 1280 and 1920 px. Keyboard-only pass. 200% zoom.

**Design checks:** `node .claude/skills/hallmark/scripts/sloplint.mjs site/account.html site/signin.html --scope app --render` until there are no FAILs, every REFLEX fixed or waived with a reason, and the home page re-linted to show it's unchanged.

**Review:** `/security-review` on the branch, then `/code-review high`. Every finding is fixed or answered in the commit message.

---

## 11. Going live (part of the autonomous run, per D12)

1. Merge `guest-portal` into `main` and bump `?v=` on changed CSS and JS.
2. Run `uv sync` (the new dependencies), `npm --prefix web run build`, then `systemctl --user restart savannah.service`.
3. Check on :8800/site/ and on https://southpearlstays.com: the home page, the sign-in page, `/account` sending a signed-out visitor to sign-in, and that the API answers. This is read-only: **no real account, booking or payment is made on the live site.**
4. Record what changed in Claude's memory for this project, and update the guest-website note.
5. Leave `handoff/guest-portal/DONE.md` with what shipped, what's waiting on you (§ 9), and anything that was decided along the way.

**Stop rule:** if a step would need your keys, your accounts, real money, or a guess about something this plan doesn't settle, Claude builds the safe version, writes the open question at the top of `DONE.md`, and moves on rather than stopping.

---

## 12. Done means

- A guest can make an account with email and password (and with Google once § 9 is done) and sign in, out, and back in on any device.
- They see every website stay booked with their verified email, past and upcoming, with the conversation.
- They can book again with their details filled in, change dates (pay or get the difference), change guests, and cancel with the policy's refund, all reflected in Hospitable, Stripe, the Inbox and their email.
- Billing shows every payment and refund with receipts, an invoice per stay, and their saved cards.
- Felipe sees every change in the Inbox and can cancel with a full refund from Savannah.
- Booking without an account works exactly as before.
- All tests pass, sloplint is clean (app scope), and security and code review findings are resolved. The live site serves it.

## 13. Not in this phase

- Airbnb and Vrbo stays in the portal (D2)
- Door codes or wifi in the portal (D10)
- Text messages
- Passkeys
- Self-serve home switching (D4)
- Coupons
- Deposits or split payments
- Other currencies
- A mobile app

## Sources checked
- [Hospitable: Updating Reservations](https://developer.hospitable.com/docs/public-api-docs/doiwsvlu4x6qr-updating-reservations), read Dec 17, 2026
- [Hospitable: Changelog](https://developer.hospitable.com/docs/public-api-docs/changelog-changelog)
- [Google: Manage OAuth clients](https://support.google.com/cloud/answer/15549257)
