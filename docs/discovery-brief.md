# Discovery brief: turning internal IT and HR requests into actions

> **This is a fictional scenario.** Orchard Row Co., its teams and its people are invented.
> No real customer was interviewed. The constraints are plausible, not observed.

## Customer
The shared **People & IT helpdesk** at Orchard Row, a 1,200-person logistics company. Two
coordinators read a single inbox and sort requests by hand into five queues: IT service desk,
IT security, payroll, benefits, and HR people partners.

## What is broken
- Requests arrive as free text: "it's broken", "locked out", a payslip complaint, and now and
  then a real security incident or a harassment complaint.
- Coordinators lose time asking the same follow-up questions ("which system? which floor?").
- An earlier chatbot pilot was switched off after it labelled a stolen-laptop report "low
  priority" because the employee wrote "no rush, but..." in the message.

## The constraints that shape the design
1. **Security incidents and sensitive HR matters must reach a human immediately,** whatever
   an AI says on a given day. The security lead will not accept "the model usually catches it".
2. **Nothing is sent to an employee unless a person has approved it,** except plain questions
   asking for missing details.
3. A reviewer must be able to **pause, change, and resume** an action, and two reviewers must
   never execute the same one twice.
4. Work must survive a restart: a request cannot vanish because a server rebooted.
5. Only SQLite or Postgres is approved. No new queue or workflow platform this year.

## What success looks like
- Complete, ordinary requests land in the right queue with no coordinator touching them.
- Incomplete requests get one precise question back, not a guess.
- **Zero** missed escalations on the safety set, including when the AI step is broken.
- Every action has a recorded reason and the rule that caused it.

## Out of scope
Real ticketing integration, single sign-on, languages other than English, attachments,
multi-turn conversations with the requester, and any customer-facing use.

## Open questions I could not answer without a real customer
- How many reviews per day can the team realistically absorb? (That sets how much auto-drafting is wise.)
- Which phrases do employees really use to describe an incident? My rule list is a guess.
- Is routing a request to the wrong team worse than asking one extra question?
