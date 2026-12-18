# Guest portal: done

Shipped Dec 18, 2026. It's live on southpearlstays.com. Branch `guest-portal` was merged into `main` (fast-forward, last commit 1a5e187). The service was restarted and the pages checked on :8800 and on the public address.

## What you need to do

1. **Turn on Google sign-in.** Open Savannah → Settings → Website → Guest accounts and paste the Client ID and client secret you saved from Google Cloud. The "Continue with Google" button shows on the site once both are saved. Until then guests sign in with email and password, which works now.
2. **Card payments need your Stripe key.** The live site still says "request to book" because no Stripe key is saved, so nothing is charged. Changes and cancellations work either way. Money moves only once the key is in Settings → Website: guests pay differences and refunds go back automatically.
3. **Optional:** add a business name and mailing address for invoices (same panel). Without them, invoices show "South Pearl", your name, "Englewood, Colorado" and the STR registration, with no street number.

## What shipped

- **Sign in** (`/signin`): email and password, plus Google once it's set up. Email codes confirm the address, and there's a forgot-password flow.
- **Your stays** (`/account`): upcoming and past website stays. Each stay page has the conversation with you and a Message box.
- **Change a stay:** dates and guests, on the strip of nights with the guest's own nights outlined. Kept nights keep their price, new nights cost today's price, and tax is worked out again.
  - If the change costs more, the guest pays the difference on Stripe first, then Hospitable is moved.
  - If it costs less, Hospitable is moved first, then the difference is refunded.
  - Inside 5 days only adding nights at the end works; anything else is a message to you.
- **Cancel:** the refund is worked out with D3 and shown line by line before the guest confirms. The refund goes first, then Hospitable cancels.
- **Billing:** payments and refunds with Stripe receipts, invoices (SP-2026-0001…, printable) and saved cards, which guests can remove.
- **Your details:** name, phone, email (a new email is confirmed again), password, Google connect and disconnect, billing address, and delete account (bookings stay, unlinked).
- **In Savannah:**
  - The Inbox has **Cancel and refund in full** on website stays.
  - Settings → Website → Guest accounts shows the Google keys, the invoice details and the latest accounts.
- **Emails to guests:** booked, changed and cancelled, each sent once.
- **Tests:** 67, all against local stand-ins for Stripe, Hospitable, Resend and Google. Nothing real was touched. Run them with `uv run pytest`. `tests/instance.py` runs a throwaway copy on :8899 for clicking through (launch config "portal-test").
- **Database:** a backup from before the new columns is at `data/backups/savannah-before-guest-portal-2026-12-18.db`.

## Reviews and what they changed

- **Security review:** it found 2 high issues, both fixed with tests.
  1. **Reset and confirm links followed the request's host.** They were built from the Host / X-Forwarded-Host header, so a script could get a real reset email pointing at another site. Emailed links now use only the address saved in Settings, and the cross-site check ignores X-Forwarded-Host. Checked live: the site's own origin passes and a foreign origin gets 403.
  2. **A Google link could survive the real owner proving the email.** Someone could sign up with your address, connect their Google, and keep it after you proved the email. Now:
     - Connecting Google needs a confirmed email.
     - A password reset drops any Google link made before the email was proved.
     - Confirming from a browser that isn't signed in to the account drops it too and signs out every other device.
- **Code review:** it found 7 issues, all fixed with tests.
  - A late cancel retried after Stripe failed partway could refund twice. It now gives back only what the policy still owes.
  - Cancelling now closes any Stripe page still open for a change.
  - A new change replaces one left unpaid. Before, the guest was stuck for about half an hour.
  - Changing a request-to-book stay no longer says "you paid $X more".
  - A change the service stopped in the middle of is finished by the watcher.
  - Confirming a changed email in your own browser keeps Google and your other devices.
  - If you move a stay's dates in Hospitable, the website stops pricing changes for it (see below).

## Decisions I made that you may want to know

- **Confirming from a second device keeps the password.** The security review suggested clearing the password when the email is first confirmed from another browser. I didn't, because the usual case is signing up on a laptop and tapping the confirm button on a phone, and that would lock people out. Instead, the confirm email now says to ignore it if you didn't make an account. A Google link made earlier goes, and every other device is signed out.
- **Dates moved in Hospitable lock website changes for that stay.** The prices paid per night no longer line up with the new dates, so the guest is told to ask you. Cancelling still works (by policy, on what was paid). Your Inbox note says so.

## Still open

- **Hospitable's update call hasn't run against the real Hospitable** (D13 was "No"). The first real date change will be a guest's. If Hospitable refuses it, the stay keeps its dates, any payment is refunded automatically, and you get an Inbox note.
- **Login CSRF through a confirm link.** Someone could send a guest a confirm link for an account the sender made, which signs that guest in as the sender. That's low risk: the guest would see someone else's empty account. It isn't fixed.
- **Pre-existing lint findings.** Hallmark lint still flags two REFLEX items (7b, 22) in `site/tokens.css`. They were there before this phase.
- **Stays paid before today** get their Stripe payment read into the ledger the first time they're viewed. Their invoice number is given then too.
