# Felipe's existing auto-messages (from Hospitable)

Source: `houses-messages-original.rtf` (text) + `hospitable-rules-screenshot.png` (triggers, on/off, scope). Text copied exactly; only the RTF formatting was removed.

## Hospitable rules at a glance (screenshot, Dec 5, 2026)

| Rule | When | Homes | On? | Text in file? |
|---|---|---|---|---|
| Pre-Booking: Payment issue | New payment issue (event) | All | On | No |
| Landscaping Tomorrow | Every Thursday | All | Off | No |
| Trash Collection Tomorrow | Every Tuesday | 1 home | On | Yes |
| After a new reservation | 5 min after a new reservation | All | On | Yes |
| Check-in instructions | 4 days before check-in | Craftsman House | On | Yes |
| Check-in Instructions Cottage House | 4 days before check-in | Cottage | On | Yes |
| Pre-Check-In: Smart lock backup code | Exactly at check-in | All | On | No (Hospitable system message) |
| Restaurant Recommendations | 3 hours after check-in | All | On | Yes |
| First morning | 18 hours after check-in | All | Off | No |
| Check-out instructions | 24 hours before check-out | Both homes | On | Yes |
| Review request | 3 days after check-out | All | On | Yes (untitled last message) |

All rules apply to all platforms (Hospitable, Airbnb, Vrbo, Booking.com, Direct).

## Things to ask Felipe before importing

1. **After a new reservation** says instructions arrive "72 hours before" arrival, but the check-in rules send **4 days** before. Which is right?
2. **Trash Collection** is scoped to one home in Hospitable. Which one?
3. **%smartlock_code%** comes from Hospitable's smart-lock integration. Savannah has no lock connection. Keep check-in messages in Hospitable, find the code in Hospitable's API, or something else?
4. **Cottage check-in** mentions an attached photo. Does Hospitable's API accept attachments when Savannah sends? If not: link, or keep that one in Hospitable?
5. **Payment issue, Landscaping, First morning**: no text in the file. Bring them over (Felipe pastes the text) or skip?
6. Review request uses **%listing_city%** and **%platform%**, which Savannah's merge fields don't fill yet.

## Merge fields used

`%guest_first_name%` `%listing_name%` `%check_in%` `%check_in_hour%` `%check_out%` `%check_out_hour%` `%smartlock_code%` `%host_first_name%` `%listing_city%` `%platform%`

Savannah fills today: guest_first_name, check_in_hour, check_out_hour, host_first_name (+ checkin_date / checkout_date / home). **Missing:** check_in, check_out (date names differ), listing_name, listing_city, platform, smartlock_code.

## Trash Collection Tomorrow

- **When:** Every Tuesday
- **Homes:** One home (photo in Hospitable; confirm which)
- **In Hospitable:** On

```text
Hi %guest_first_name%! I hope you're enjoying your stay. Just a quick and friendly reminder, trash collection is on Wednesdays between 7 am and 3 pm. If it’s not too much trouble, could you please place the bins by the curb this evening and bring them back in tomorrow afternoon? I really appreciate your help with this!
```

## After a new reservation

- **When:** 5 minutes after a new reservation
- **Homes:** All homes
- **In Hospitable:** On

```text
Hi %guest_first_name%!

Thanks for booking with us! Your reservation is confirmed, and we're looking forward to having you! 🎉
You'll receive your check-in instructions and property access details 72 hours before your scheduled arrival. If you have any questions in the meantime, feel free to reach out anytime!
```

## Check-in instructions: Craftsman House (main house)

- **When:** 4 days before check-in
- **Homes:** Craftsman House
- **In Hospitable:** On

```text
Hi %guest_first_name%! 

This is Felipe, your host for your upcoming stay at %listing_name%!
Here are your check-in instructions:

Check-in: %check_in% at %check_in_hour% (unless we agreed otherwise).
Check-out: %check_out% at %check_out_hour% (no exceptions).

📍 3234 S Pearl St, Englewood, CO 80113
The house has a RED DOOR.

🅿️ Parking: the driveway (preferred) or the street in front of the house. Both are free.

🔑 Getting in
1. Press ⌂ (bottom left) to light up the keypad.
2. Enter your code: %smartlock_code%

Any questions? Don't hesitate to reach out through the app or phone!
```

## Check-in instructions: Cottage House

- **When:** 4 days before check-in
- **Homes:** Cottage
- **In Hospitable:** On

```text
Hi %guest_first_name%! 

This is Felipe, your host for your upcoming stay at %listing_name%!
Here are your check-in instructions:

Check-in: %check_in% at %check_in_hour% (unless we agreed otherwise).
Check-out: %check_out% at %check_out_hour% (no exceptions).

⚠️ You’re staying in the BACK house, not the one facing the street.
📍 Navigate with this pin: https://maps.app.goo.gl/QfzGXCDYQU9n5TLUA
It takes you to the alley behind the lot (between S Pearl and S Washington).

🔑 Getting in
Open the gate next to the garage (see the image attached)
Walk to the front door.
Press ⌂ (bottom left) to light up the keypad.
Enter your code: %smartlock_code%

🅿️ Park in the garage or anywhere on the streets (it's free)
- The garage: Go through the door at the back of the garage, and press the big white button on the back wall. Then pull in.

No G-Maps? Set your GPS to the alley behind 3234 S Pearl St, Englewood, CO 80113 (not the front house).
Below is a photo of what the entrance looks like at night.
```

## Restaurant recommendations

- **When:** 3 hours after check-in
- **Homes:** All homes
- **In Hospitable:** On

```text
Hi %guest_first_name%! 👋

Here are a few local favorites near the house, perfect for a night off from cooking:

🍜 ZOMO: Fresh, flavorful Asian dishes in a fun, lively spot
🍷 One Barrel American Bistro & Wine Bar: Comfort food and a great wine list
🍝 Undici Ristorante: Authentic Italian, great for a special dinner
🍣 Aki Japanese Restaurant: Delicious sushi and Japanese classics
🍕 Pino's Place: Tasty, affordable Italian that's easy on the wallet

🛒 Groceries
• Walmart and King Soopers: about 1 mile away
• Costco, Whole Foods and Sprouts: within 3 miles

🥕 Bonus: if you're here between May and November, don't miss the South Pearl Street Farmers Market on Sundays for fresh local food!

Enjoy your stay, and let me know if you need anything at all.

Felipe
```

## Check-out instructions

- **When:** 24 hours before check-out
- **Homes:** Both homes
- **In Hospitable:** On

```text
Hi %guest_first_name%! 

I hope you're having a wonderful stay! Just a friendly reminder that check-out is tomorrow by %check_out_hour%.

Our check-out instructions are quite simple:
✅ Wash and put away any dishes you've used
✅ Log out of your personal accounts on the TV

That's all. Our cleaning team is on a tight schedule, so we're not able to offer late check-outs. Thanks so much for understanding.

If you have any questions, just let me know. 
Safe travels, and I hope to host you again!
%host_first_name%
```

## Review request (title not in the file; matched by content)

- **When:** 3 days after check-out
- **Homes:** All homes
- **In Hospitable:** On

```text
Hi %guest_first_name%,

It was a pleasure hosting you in %listing_city%. We will certainly be leaving you a great review for your stay and I hope you have more great trips with %platform%.

If you ever come back, please let us know, we’d be happy to accommodate you again!

If you ever have any suggestions for how we could have improved your stay, please do not hesitate to let us know right here, as we are constantly working to improve the experience for everyone.

Thanks,
%host_first_name%
```
