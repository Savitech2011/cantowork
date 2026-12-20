"""
Canto Prospector — CantoWork's client-finding engine.

Finds businesses that fit the user's ideal customer, reads their public
websites for buying signals, works out who to contact and whether that
address is reachable, scores the fit, and runs every outgoing email through a
deterministic safety check and the user's approval before anything is sent.

Modules
-------
store      SQLite pipeline (companies, facts, contacts, outbox, replies, opt-outs)
discover   find businesses (OpenStreetMap, no key) + manual / web-search imports
siteread   read a company's website and turn what's there into facts
contacts   find people and addresses, check MX, tag how reachable each one is
fit        deterministic fit score against the saved target profile
outreach   pre-send safety check, compliance footer, sending, reply triage

Python does the collecting and the safety work; the calling agent does the
judgment (which leads matter, what to say), guided by the find-clients
playbook in skill_library/core/sales/find-clients.
"""
