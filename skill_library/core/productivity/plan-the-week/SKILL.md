---
name: plan-the-week
description: Build a realistic weekly or daily plan from the user's tasks, calendar and priorities, with time blocks and reminders.
---

# Plan the week

1. **Collect** — ask for or gather: open tasks, deadlines, fixed calendar events
   (`google_workspace` calendar), recurring commitments, and how many focused hours
   the user realistically has.
2. **Prioritise** — mark each task:
   - Must (deadline or blocking others) · Should (important, flexible) · Could.
   - Estimate each in hours; add 25% for anything new or uncertain.
3. **Check capacity** — sum Musts + Shoulds against available hours. If it doesn't
   fit, say so plainly and propose what to drop or move. Don't plan a 60-hour week
   for a 40-hour person.
4. **Block time**
   - Deep work in the user's best hours (ask), in 60–120 minute blocks.
   - Batch small tasks (email, admin) into one or two slots a day.
   - Leave ~20% unplanned for interruptions.
   - Put the hardest Must early in the week.
5. **Present** as a day-by-day table, then the list of dropped/deferred items.
6. **Make it real** (with the user's OK): create calendar blocks, `set_reminder` for
   deadlines, and offer a short end-of-day check-in with `schedule_task`.

At the end of the week, offer a 5-minute review: what got done, what slipped and
why, what carries over.
