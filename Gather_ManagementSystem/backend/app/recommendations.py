"""Event recommendations for attendees: loads the data, runs the engine, optionally asks the AI.

The scoring is in recommend.py and the AI step in recommend_ai.py. This file only touches the database.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import llm, models, recommend, recommend_ai, schemas, services
from .models import utcnow

MAX_HISTORY = 200   # the most recent registrations that shape someone's taste
MAX_EXCLUDE = 100
MAX_PEER_EVENTS = 900   # stays under SQLite's 999 bound-variable limit on older versions


def _candidate(e: models.Event, counts: dict) -> recommend.Candidate:
    registered, _, waitlisted = counts.get(e.id, (0, 0, 0))
    return recommend.Candidate(
        id=e.id, title=e.title, category=e.category, venue=e.venue, organizer_id=e.owner_id,
        organizer=e.owner.host_name if e.owner else "", starts_at=e.starts_at, ends_at=e.ends_at,
        capacity=e.capacity, registered=registered, waitlisted=waitlisted, description=e.description)


def _past(a: models.Attendee) -> recommend.Past:
    e = a.event
    return recommend.Past(
        event_id=e.id, title=e.title, category=e.category, venue=e.venue, organizer_id=e.owner_id,
        organizer=e.owner.host_name if e.owner else "", starts_at=e.starts_at, ends_at=e.ends_at,
        status=a.status, checked_in=a.checked_in, event_status=e.status)


def recommendations(db: Session, user: models.User, limit: int = 6, use_ai: bool = False,
                    exclude: list[int] | None = None) -> schemas.RecommendationList:
    now = utcnow()
    counts = services.counts_by_event(db)
    events = {e.id: e for e in services.open_events(db)}
    candidates = [_candidate(e, counts) for e in events.values()]

    mine = db.scalars(select(models.Attendee).join(models.Event).where(models.Attendee.user_id == user.id)
                      .order_by(models.Event.starts_at.desc()).limit(MAX_HISTORY)).all()
    history = [_past(a) for a in mine]

    # Everyone else with an account who holds a confirmed spot at an event the person joined, or at an open one.
    # Only accounts count: addresses typed in by an organizer are not verified, so they are never linked to a person.
    relevant = list(dict.fromkeys([p.event_id for p in history] + list(events)))[:MAX_PEER_EVENTS]  # a list: in_() wants a sequence
    others = db.execute(select(models.Attendee.user_id, models.Attendee.event_id).where(
        models.Attendee.event_id.in_(relevant), models.Attendee.status == "confirmed",
        models.Attendee.user_id.is_not(None), models.Attendee.user_id != user.id)).all()

    skip = list(dict.fromkeys(exclude or []))[:MAX_EXCLUDE]
    # The AI gets a few more than will be shown, so it has something to choose between.
    wide = min(len(candidates), limit + 4) if use_ai else limit
    result = recommend.recommend(candidates, history, others, now, limit=wide, exclude=skip)
    by_id = {c.id: c for c in candidates}

    picks = None
    if use_ai and llm.enabled():
        pool = [(by_id[r.event_id], r) for r in result.items]
        picks = recommend_ai.refine(user.id, pool, history, result.profile, limit)
    items = recommend_ai.apply(result.items, picks, limit)

    out = [schemas.EventRecommendation(
        event=services.to_public(events[r.event_id], counts), score=r.score, match=r.match,
        reason=r.ai_reason or r.reasons[0], reasons=r.reasons, warning=r.warning, source=r.source)
        for r in items]
    return schemas.RecommendationList(items=out, ai_available=llm.enabled(),
                                      ai_used=any(i.source == "ai" for i in out), cold_start=result.cold_start)
