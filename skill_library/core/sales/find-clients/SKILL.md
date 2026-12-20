---
name: find-clients
description: Find potential clients for the user's business and win them over with honest, personal outreach, using the prospector tool (Canto Prospector). Use for ANY request to find leads, customers, prospects or clients, build a lead list, do cold outreach, or follow up with prospects.
---

# Find clients (Canto Prospector)

**Rule for every CantoWork agent:** when the job is finding potential clients,
leads or customers, or contacting them, use the `prospector` tool. Don't build
lead lists by hand from web searches, the browser or memory. If you do find a
lead some other way (web search, a directory, something the user pasted), add
it with `prospector action='import'` so it gets researched, scored, checked
for opt-outs and safety-checked like every other lead.

## 1. Know what you're selling and to whom (setup)
Call `prospector action='setup'` with no fields to see what's saved. Fill the gaps
by asking the user. One short question at a time, and only what's missing:
- **offer**: what they sell, in one sentence, plus `offer_details` (prices,
  proof, guarantees they actually stand behind). Emails can only claim what's here.
- **industries** and **locations**: who to look for and where.
- **decision_roles**: who says yes (owner, practice manager, marketing lead).
- **wanted_signals** / **excluded_signals**: which facts make a lead better or
  rule it out (setup lists every fact kind with what it means). Pick the
  signals that match the offer. Selling booking software → `no_online_booking`.
  Selling websites → `no_website`, `outdated_copyright`, `not_mobile_ready`.
  Selling ads management → `ads_google`, `ads_meta`.
- **sender_name, sender_company, sender_email, sender_address**: required
  before any cold email can go out. The postal address is a legal requirement
  (CAN-SPAM) and goes in the footer automatically.

## 2. Find and research
- `find` with `business_type` + `location` uses OpenStreetMap: free, and
  best for businesses with premises. It researches the results automatically.
- When coverage is thin (trades, online-only businesses, B2B), search the web
  (`default_web_search`) for real company names and sites, then `import` them
  with a `source` note.
- `research` reads each website (signals + people + published emails), checks
  that the domain can receive mail, and scores fit.
- `shortlist` ranks leads with reasons and their best reachable contact.
- `lead` gives one company's full dossier before you write to them.

See `references/qualify-leads.md` for judging fit beyond the score.

## 3. Write (draft)
Read `references/write-outreach.md` before drafting. In short:
- One company, one email, one reason. The reason is a real fact from its
  dossier (confidence 0.8 or higher), tied to a problem the offer solves.
- First email: under 90 words, no links, no pitch deck, one easy question.
- Up to two follow-ups (`step` 2 and 3, `send_after_hours` 72-120), each with
  a new angle and shorter than the last. Never "just following up".
- Don't write a signature or opt-out line. The footer is added for you.
- `draft` runs the safety check. If it fails, fix exactly what it lists and try again.

## 4. Approval, then send
Nothing goes out without the user saying yes.
1. `outbox` → show the user each pending email (to, subject, body).
2. When they approve, `approve` with those ids and `user_confirmed=true`.
3. `send` with `user_confirmed=true`. With SMTP configured it sends itself,
   spaced out and within the daily limit. Otherwise it hands back the batch:
   send each one through the user's connected Gmail/Outlook (`use_plugin`),
   then `mark_sent` with the ids that went out.

Business Builder employees and team agents can't get the user's approval
themselves. They draft into the outbox and report "N emails waiting for your
approval in the Prospector outbox". They never approve or send.

## 5. Replies
Log every reply with `reply` (from_email + body). It classifies the reply,
stops follow-ups to that company, and tells you the next step. Opt-outs,
complaints and bounces are handled by rules you can't override. See
`references/handle-replies.md`.

## Non-negotiables
- Never invent facts, customers, numbers, mutual connections or prior conversations.
- Never email an opted-out address, a guessed address, or anyone who said no.
- Contact businesses through business addresses only. Never target
  private individuals or consumers at home.
- If someone asks whether the email was automated or AI-assisted, say yes.
- Respect the daily send limit. Fewer, better emails beat volume.
