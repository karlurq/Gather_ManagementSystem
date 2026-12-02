"""Event budget tracking: the arithmetic, kept apart from the database so it is easy to read and test.

Money is always a whole number of cents (the smallest unit), so totals never drift the way decimals
stored as floating point do. It is turned back into a normal amount only on the way out of the API.

The forecast is what an event is expected to cost (or bring in) given what is known today: the actual
amount of a line when it has been recorded, otherwise its planned amount. A cancelled event counts only
what was actually recorded, because the plans will not happen.
"""
import os
import re

KINDS = ("expense", "income")
NEAR_LIMIT = 90  # percent of the budget at which an event is "almost used up"
DEFAULT_CURRENCY = "PHP"


def currency() -> str:
    """The one currency of this site: CURRENCY in backend/.env, as a three-letter code."""
    code = os.getenv("CURRENCY", "").strip().upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else DEFAULT_CURRENCY


def money(cents: int | None) -> float | None:
    return None if cents is None else cents / 100


def forecast(item: dict, cancelled: bool = False) -> int:
    if item["actual_cents"] is not None:
        return item["actual_cents"]
    return 0 if cancelled else item["planned_cents"]


def health(limit: int | None, expected_spend: int) -> str:
    """"none" (no budget set), "ok", "near" or "over". Spending exactly the budget is not over it."""
    if limit is None:
        return "none"
    if expected_spend > limit:
        return "over"
    if limit and expected_spend * 100 >= limit * NEAR_LIMIT:
        return "near"
    return "ok"


def used_percent(limit: int | None, spend: int) -> int | None:
    """Whole percent of the budget used, rounded so it never reads 100 while under, or 100 while over."""
    if not limit:
        return None
    return spend * 100 // limit if spend <= limit else -(-spend * 100 // limit)


def _totals(limit: int | None, items: list[dict], cancelled: bool) -> dict:
    """Everything in cents."""
    out = {}
    for kind in KINDS:
        mine = [i for i in items if i["kind"] == kind]
        out[f"planned_{kind}"] = sum(i["planned_cents"] for i in mine)
        out[f"actual_{kind}"] = sum(i["actual_cents"] or 0 for i in mine)
        out[f"forecast_{kind}"] = sum(forecast(i, cancelled) for i in mine)
        # Recorded but not yet paid (expenses) or received (income).
        out[f"outstanding_{kind}"] = sum(i["actual_cents"] or 0 for i in mine if not i["paid"])
    out["limit"] = limit
    out["remaining"] = None if limit is None else limit - out["forecast_expense"]
    out["planned_net"] = out["planned_income"] - out["planned_expense"]
    out["actual_net"] = out["actual_income"] - out["actual_expense"]
    out["forecast_net"] = out["forecast_income"] - out["forecast_expense"]
    return out


def _report(totals: dict, items: list[dict], cancelled: bool) -> dict:
    """The totals of one event (or of all of them) as the API sends them."""
    limit, spend = totals["limit"], totals["forecast_expense"]
    return {
        **{key: money(value) for key, value in totals.items()},
        "used_percent": used_percent(limit, spend),
        "health": health(limit, spend),
        "items": len(items),
        "awaiting_actual": 0 if cancelled else sum(1 for i in items if i["actual_cents"] is None),
    }


def _categories(items: list[dict], cancelled: bool) -> list[dict]:
    groups: dict[tuple[str, str], dict] = {}
    for item in items:
        name = " ".join(item["category"].split()) or "Other"
        g = groups.setdefault((item["kind"], name.lower()),
                              {"kind": item["kind"], "name": name, "planned": 0, "actual": 0, "forecast": 0, "items": 0})
        g["planned"] += item["planned_cents"]
        g["actual"] += item["actual_cents"] or 0
        g["forecast"] += forecast(item, cancelled)
        g["items"] += 1
    ordered = sorted(groups.values(), key=lambda g: (KINDS.index(g["kind"]), -g["forecast"], g["name"].lower()))
    return [{**g, "planned": money(g["planned"]), "actual": money(g["actual"]), "forecast": money(g["forecast"])}
            for g in ordered]


def item_out(item: dict) -> dict:
    actual, planned = item["actual_cents"], item["planned_cents"]
    return {
        "id": item["id"], "kind": item["kind"], "category": item["category"], "description": item["description"],
        "vendor": item["vendor"], "notes": item["notes"], "paid": item["paid"],
        "planned": money(planned), "actual": money(actual),
        "difference": None if actual is None else money(actual - planned),
    }


def summarize_event(event: dict, items: list[dict], registered: int) -> dict:
    cancelled = event["status"] == "Cancelled"
    totals = _totals(event["budget_limit_cents"], items, cancelled)
    summary = _report(totals, items, cancelled)
    summary["registered"] = registered
    summary["cost_per_person"] = money(round(totals["forecast_expense"] / registered)) if registered else None
    return {
        "summary": summary,
        "categories": _categories(items, cancelled),
        "items": [item_out(i) for i in items],
    }


def summarize_all(events: list[dict], items_by_event: dict[int, list[dict]]) -> dict:
    """One row per event, and totals across them.

    "Budgeted" and "remaining" cover only events that have a budget set and are not cancelled, so spending on
    an event without one never makes the others look overspent, and a cancelled event's budget is not
    counted as money still available.
    """
    rows, every, limited = [], [], []
    for event in events:
        items = items_by_event.get(event["id"], [])
        cancelled = event["status"] == "Cancelled"
        totals = _totals(event["budget_limit_cents"], items, cancelled)
        rows.append({"id": event["id"], "title": event["title"], "status": event["status"],
                     "starts_at": event["starts_at"], **_report(totals, items, cancelled)})
        every.append(totals)
        if totals["limit"] is not None and not cancelled:
            limited.append(totals)

    def add(group: list[dict], key: str) -> int:
        return sum(t[key] for t in group)

    keys = [f"{stage}_{kind}" for stage in ("planned", "actual", "forecast", "outstanding") for kind in KINDS]
    keys += ["planned_net", "actual_net", "forecast_net"]
    overall = {key: money(add(every, key)) for key in keys}
    overall.update({
        "budgeted_events": len(limited),
        "limit": money(add(limited, "limit")) if limited else None,
        "remaining": money(add(limited, "remaining")) if limited else None,
        "over_budget": sum(1 for r in rows if r["health"] == "over"),
    })
    return {"totals": overall, "events": rows}
