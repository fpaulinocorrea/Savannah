# Felipe's decisions (Step 3, Dec 5, 2026)

## Triggers to build

| Trigger | Source | Notes |
|---|---|---|
| Before/after check-in, before/after check-out | existing | already in `scheduled.py` |
| After a new reservation (x min/hours) | Hospitable | uses `booking_date`; reservation webhook speeds it up |
| Weekly day + time | Hospitable | trash (Tue), landscaping (Thu); to guests staying that night |
| Inquiry / request-to-book events | Hospitable | new inquiry, request to book, pre-approval, special offer, denied; send via `/inquiries/{id}/messages` |
| Reservation changed (dates / guests) | new | webhook `reservation.changed` with `dates_changed` / `guests_changed`, plus a check during polling |
| Returning guest | new | same guest stayed before → different welcome text |
| Weather / seasonal notes | new | AI-written kind (Phase E) |

Not chosen: question auto-reply, cancellation, extend-your-stay, long-stay, no-reply nudge, same-day turnover.
Not possible: **New payment issue** (no API event).

## Import answers

1. **72 h vs 4 days** → **4 days.** Check-in rules stay at 4 days before check-in; the "After a new reservation" text that says 72 hours needs changing to 4 days. The import copies text exactly, so flag this line in the editor for Felipe to approve the change.
2. **Trash Collection** → **Craftsman House** only.
3. **%smartlock_code%** → **fetch from Hospitable** (`GET /reservations/{id}?include=smartlock_code`, PAT only, or `/reservations/{id}/enrichment`). Needs one live test. Code missing → hold for Felipe's OK, never send blank.
4. **Cottage photo** → **attach** with `images: [url]` on send. Felipe uploads the photo once per home. ⚠️ Hospitable needs a public web link; Savannah runs locally, so the photo must be served through the tunnel (today it blocks browsing) or hosted elsewhere. Decide in Phase C/D.
5. **Payment issue, Landscaping, First morning** → **import empty and off**, tagged "needs text". Payment issue also tagged "can't trigger from Savannah".
6. **%listing_city% / %platform%** → fill from Hospitable (`property.address.city`, `reservation.platform`). Platform names: airbnb→Airbnb, homeaway→Vrbo, booking→Booking.com, direct→Direct, manual→Manual.

## API facts found in the audit (developer.hospitable.com)

- Send message: `body`, `images[]` (URLs), `sender_id`. Limits: 2 messages per minute per reservation, 50 every 5 minutes.
- Reservation: `platform`, `guests.{total,adult_count,child_count,infant_count,pet_count}`, `check_in`/`check_out` datetimes, `booking_date`, `conversation_language_code`, `reservation_status.current.category`.
- Property: `address.{city,street,state,postcode,display}`, `picture`, `timezone`, `checkin`/`checkout`, `house_rules`.
- Webhooks: `reservation.created`, `reservation.changed` (triggers: status_changed, dates_changed, guests_changed, checkin_changed…), message, review, property. Signature = HMAC-SHA256, secret = base64 of the account email.
- Hospitable's own scheduled messages: `GET /reservations/{id}/scheduled-messages` (title, scheduled_for, sent_at, cancelled_at, rule), plus cancel/restore. Use it for the real "Hospitable may also send this" check.
- Existing gap: `send_now` doesn't re-check for cancellation before sending a waiting message.
