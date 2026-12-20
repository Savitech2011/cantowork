# Handling replies

Log every reply with `prospector action='reply'`. Follow-ups to that company
stop automatically the moment they reply. The tool returns a category and a
next step:

| Category | What you do |
|---|---|
| interested | Answer what they asked first. Then propose two specific times (or the user's booking link). Keep it short. Tell the user. |
| question | Answer plainly, only from `offer_details`. Anything you can't answer from there goes to the user first. One question back, at most. |
| wrong_person | One-line thanks, ask who handles it. Then write to that person, mentioning the referral. |
| not_interested | Don't reply. One "no" is final. They're added to the opt-out list. |
| opt_out | Never reply, never ask why. Already on the opt-out list, and queued mail is cancelled. |
| hostile | Never reply. Tell the user straight away. Complaints, legal threats and data-protection questions are theirs to handle. |
| bounce | The address is marked bad. Find another contact at that company, or drop it. |
| away | Do nothing. Resume after their return date if there is one. |

Replies are drafted with `step=0` (no footer, no length limit for a first
touch) and still need the user's approval before sending.

## Tone for replies
Match their register. If they write two lines, you write two lines.
Don't oversell, don't push for a meeting before they've asked for more,
and never "circle back" after a no.

## Objections, briefly
Find the real concern before answering it:
- **"Too expensive"**: ask what they're comparing it with. Then show the cost of the problem, not a discount.
- **"We already have someone"**: respect it. Ask if there's one thing they wish worked better.
- **"Not now"**: ask when would be better, and whether it's OK to check in then. If they say yes, the user can schedule it.
- **"Send me info"**: send two or three lines and one question, not a brochure.
