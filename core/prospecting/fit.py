"""
Canto Prospector — fit score.

A transparent 0-100 score against the saved target profile, with the reasons
listed so the user (and the agent writing the email) can see why a lead made
the cut. The agent may refine the order with its own judgment, but this score
is reproducible: the same facts always give the same number.
"""

from __future__ import annotations

from core.prospecting import store
from core.prospecting.contacts import SENDABLE

# Facts that usually mean "has a problem worth solving" or "has budget".
DEFAULT_GOOD = {"ads_google": 8, "ads_meta": 6, "ads_other": 3, "hiring": 6, "built_by": 4, "blog_stale": 4,
                "outdated_copyright": 5, "no_online_booking": 3, "no_structured_data": 2, "not_mobile_ready": 5,
                "no_https": 4, "no_website": 6, "site_unreachable": 4}


def _words(s: str) -> set[str]:
    return {w.strip(".,;:()").lower() for w in (s or "").split() if len(w) > 2}


def score_company(company_id: str, profile: dict | None = None) -> tuple[int, list[str]]:
    profile = profile if profile is not None else store.get_profile()
    co = store.company(company_id)
    if not co:
        return 0, ["unknown company"]
    facts = {f["kind"]: f for f in store.facts_for(company_id)}
    contacts = store.contacts_for(company_id)
    score, why = 40, []

    industries = store.split_list(profile.get("industries"))
    if industries:
        hay = " ".join([co.get("category") or "", co.get("name") or "", co.get("notes") or "",
                        facts.get("found_via", {}).get("value", "")]).lower()
        if any(i.lower() in hay or (_words(i) & _words(hay)) for i in industries):
            score += 15
            why.append("+15 matches a target industry")
        else:
            score -= 10
            why.append("-10 industry not clearly a match")

    locations = store.split_list(profile.get("locations"))
    if locations:
        place = " ".join([co.get("city") or "", co.get("address") or "", co.get("country") or "",
                          facts.get("found_via", {}).get("value", "")]).lower()
        if any(l.lower().split(",")[0] in place for l in locations):
            score += 8
            why.append("+8 in a target location")

    wanted = store.split_list(profile.get("wanted_signals"))
    excluded = store.split_list(profile.get("excluded_signals"))
    weights = {k: 10 for k in wanted} if wanted else DEFAULT_GOOD
    for kind, pts in weights.items():
        if kind in facts:
            pts = round(pts * max(0.4, float(facts[kind].get("confidence") or 1)))
            score += pts
            why.append(f"+{pts} {kind.replace('_', ' ')}")
    for kind in excluded:
        if kind in facts:
            score -= 30
            why.append(f"-30 has {kind.replace('_', ' ')} (excluded)")

    sendable = [c for c in contacts if c.get("reach") in SENDABLE]
    named = [c for c in sendable if c.get("full_name")]
    roles = [r.lower() for r in store.split_list(profile.get("decision_roles"))]
    if named:
        score += 10
        why.append("+10 reachable named person")
        if roles and any(any(r in (c.get("role") or "").lower() for r in roles) for c in named):
            score += 6
            why.append("+6 contact holds a decision role")
    elif sendable:
        score += 4
        why.append("+4 reachable general inbox")
    else:
        score -= 15
        why.append("-15 no reachable email yet")

    if any(store.is_opted_out(c.get("email") or "") for c in contacts if c.get("email")):
        score = 0
        why.append("opted out - never contact")

    score = max(0, min(100, int(score)))
    store.x("UPDATE companies SET fit_score=?, fit_reasons=? WHERE id=?", (score, "; ".join(why), company_id))
    return score, why
