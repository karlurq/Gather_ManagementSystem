"""Event recommendations for attendees: the scoring engine.

Pure functions over plain dataclasses (standard library only), so the rules are easy to read and test.
Every datetime is naive UTC. Nothing here talks to the database or to an AI provider.

How an event is scored (each signal is 0 to 1, then weighted):

  category   how much of the person's past interest (attended > signed up > waitlisted > no-show,
             fading with a 180-day half-life) was in this event's category
  organizer  they have joined this organizer's events before
  venue      they have been to this venue before
  peers      people who joined the same events they did are going (cosine similarity, collaborative filtering)
  popularity how full the event already is (social proof)
  soon       how close the start is

A person with no usable history gets a "cold start" list, ranked by popularity and how soon it starts.
Full events stay in the list (they have a waitlist) but rank lower, and an event that overlaps one the
person is already registered for is flagged and ranked much lower. The final list is diversified so one
category can't take every slot.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

from .insights import DEFAULT_LENGTH

HALF_LIFE_DAYS = 180.0
MIN_PEERS_TO_MENTION = 2  # "3 people like you" is a signal; "1 person" could identify someone, so it is never shown

WEIGHTS_PERSONAL = {"category": 0.32, "peers": 0.25, "organizer": 0.10, "venue": 0.08, "popularity": 0.13, "soon": 0.12}
WEIGHTS_COLD = {"popularity": 0.55, "soon": 0.45}
FULL_FACTOR = 0.75       # a full event is still joinable through the waitlist, but a seat is better
CONFLICT_FACTOR = 0.40   # overlaps something they are already going to
REPEAT_FACTOR = 0.85     # applied per already-picked event of the same category
STRONG, GOOD = 0.50, 0.28


def norm(text: str | None) -> str:
    """Spelling and case are ignored when comparing categories, venues and so on."""
    return " ".join((text or "").lower().split())


@dataclass(frozen=True)
class Candidate:
    """An open event the person could still join."""
    id: int
    title: str
    category: str
    venue: str
    organizer_id: int | None
    organizer: str
    starts_at: datetime
    ends_at: datetime | None
    capacity: int
    registered: int
    waitlisted: int = 0
    description: str = ""

    @property
    def end(self) -> datetime:
        return self.ends_at or self.starts_at + DEFAULT_LENGTH

    @property
    def spots_left(self) -> int:
        return max(0, self.capacity - self.registered)

    @property
    def full(self) -> bool:
        return self.registered >= self.capacity


@dataclass(frozen=True)
class Past:
    """One of the person's own registrations."""
    event_id: int
    title: str
    category: str
    venue: str
    organizer_id: int | None
    organizer: str
    starts_at: datetime
    ends_at: datetime | None
    status: str            # registration: "confirmed" | "waitlisted"
    checked_in: bool
    event_status: str      # "Upcoming", "Published", "Completed", "Cancelled", ...

    @property
    def end(self) -> datetime:
        return self.ends_at or self.starts_at + DEFAULT_LENGTH


@dataclass
class Profile:
    """What the engine learned about the person. Also what the AI is told (never name or email)."""
    categories: dict[str, float] = field(default_factory=dict)
    venues: dict[str, float] = field(default_factory=dict)
    organizers: dict[int, float] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)      # normalised category -> how it was written
    counts: dict[str, int] = field(default_factory=dict)      # normalised category -> events joined
    registered_ids: set[int] = field(default_factory=set)
    attended: int = 0

    @property
    def has_taste(self) -> bool:
        return any(v > 0 for v in self.categories.values())


@dataclass
class Recommendation:
    event_id: int
    score: int                         # 0 to 100, for display
    match: str                         # "strong" | "good" | "explore" | "popular"
    reasons: list[str]
    warning: str | None = None
    signals: dict[str, float] = field(default_factory=dict)
    source: str = "rules"              # "rules" | "ai"
    ai_reason: str | None = None


@dataclass
class Result:
    items: list[Recommendation]
    profile: Profile
    cold_start: bool


def past_weight(p: Past, now: datetime) -> float:
    """How strongly one past registration says "I like this kind of event"."""
    if p.event_status in ("Cancelled", "Draft"):
        return 0.0                      # the event didn't really happen for them
    if p.checked_in:
        base = 1.0                      # they came
    elif p.status == "waitlisted":
        base = 0.5
    elif p.end <= now:
        base = 0.3                      # signed up but didn't show: a weak signal
    else:
        base = 0.8                      # confirmed for something coming up
    age_days = max(0.0, (now - p.starts_at).total_seconds() / 86400)
    return base * 0.5 ** (age_days / HALF_LIFE_DAYS)


def build_profile(history: Iterable[Past], now: datetime) -> Profile:
    prof = Profile()
    for p in history:
        prof.registered_ids.add(p.event_id)
        w = past_weight(p, now)
        if w <= 0:
            continue
        if p.checked_in:
            prof.attended += 1
        cat = norm(p.category)
        if cat:
            prof.categories[cat] = prof.categories.get(cat, 0.0) + w
            prof.counts[cat] = prof.counts.get(cat, 0) + 1
            prof.labels.setdefault(cat, p.category.strip())
        venue = norm(p.venue)
        if venue:
            prof.venues[venue] = prof.venues.get(venue, 0.0) + w
        if p.organizer_id is not None:
            prof.organizers[p.organizer_id] = prof.organizers.get(p.organizer_id, 0.0) + w
    return prof


def peer_similarity(my_events: set[int], registrations: Iterable[tuple[object, int]]) -> tuple[dict[object, float], dict[object, set[int]]]:
    """Cosine similarity between the person and every other person, from who joined which event.

    `registrations` is (person key, event id) for everyone else. Returns (similarity by person, events by person).
    People who share no event with the person are left out.
    """
    by_peer: dict[object, set[int]] = {}
    for key, event_id in registrations:
        by_peer.setdefault(key, set()).add(event_id)
    sims: dict[object, float] = {}
    if my_events:
        for key, events in by_peer.items():
            shared = len(my_events & events)
            if shared:
                sims[key] = shared / math.sqrt(len(my_events) * len(events))
    return sims, by_peer


def _relative(value: float, best: float) -> float:
    return value / best if best > 0 else 0.0


def _starts_phrase(delta_hours: float) -> str:
    if delta_hours < 24:
        n = max(1, round(delta_hours))
        return f"Starts in about {n} hour{'s' if n != 1 else ''}."
    n = round(delta_hours / 24)
    return "Starts tomorrow." if n == 1 else f"Starts in about {n} days."


def recommend(candidates: Iterable[Candidate], history: Iterable[Past], registrations: Iterable[tuple[object, int]],
              now: datetime, limit: int = 6, exclude: Iterable[int] = ()) -> Result:
    history = list(history)
    registrations = list(registrations)  # read twice below
    prof = build_profile(history, now)
    skip = set(exclude) | prof.registered_ids
    pool = [c for c in candidates if c.id not in skip and c.end > now and c.starts_at > now]

    sims, _ = peer_similarity(prof.registered_ids, registrations)
    peers_on: dict[int, list[float]] = {}
    for key, event_id in registrations:
        if key in sims:
            peers_on.setdefault(event_id, []).append(sims[key])

    best_cat = max(prof.categories.values(), default=0.0)
    best_venue = max(prof.venues.values(), default=0.0)
    best_org = max(prof.organizers.values(), default=0.0)
    cold = not prof.has_taste and not sims
    weights = WEIGHTS_COLD if cold else WEIGHTS_PERSONAL

    # Things the person is already going to, for clash detection.
    going = [p for p in history if p.end > now and p.event_status not in ("Cancelled", "Draft")]

    scored: list[tuple[Recommendation, Candidate]] = []
    for c in pool:
        cat = norm(c.category)
        days = max(0.0, (c.starts_at - now).total_seconds() / 86400)
        peer_sims = peers_on.get(c.id, [])
        signals = {
            "category": _relative(prof.categories.get(cat, 0.0), best_cat),
            "venue": _relative(prof.venues.get(norm(c.venue), 0.0), best_venue) if norm(c.venue) else 0.0,
            "organizer": _relative(prof.organizers.get(c.organizer_id, 0.0), best_org) if c.organizer_id is not None else 0.0,
            "peers": 1 - math.exp(-1.5 * sum(peer_sims)),
            "popularity": min(1.0, c.registered / c.capacity) if c.capacity > 0 else 0.0,
            "soon": 1 / (1 + days / 14),
        }
        raw = sum(weights[k] * signals[k] for k in weights)

        clash = next((p for p in going if c.starts_at < p.end and p.starts_at < c.end), None)
        factor = (FULL_FACTOR if c.full else 1.0) * (CONFLICT_FACTOR if clash else 1.0)
        value = raw * factor

        reasons = _reasons(c, prof, signals, weights, len(peer_sims), days, cold)
        match = "popular" if cold else "strong" if value >= STRONG else "good" if value >= GOOD else "explore"
        warning = f"Overlaps with “{clash.title}”, which you're already registered for." if clash else None
        scored.append((Recommendation(c.id, round(value * 100), match, reasons, warning, signals), c))

    return Result(_diversify(scored, limit), prof, cold)


def _reasons(c: Candidate, prof: Profile, s: dict[str, float], weights: dict[str, float], peers: int, days: float, cold: bool) -> list[str]:
    """Plain sentences built only from facts we hold, strongest signal first."""
    cat = norm(c.category)
    ranked: list[tuple[float, str]] = []
    if s["category"] >= 0.25 and cat in prof.counts:
        n = prof.counts[cat]
        label = prof.labels.get(cat, c.category)
        ranked.append((weights.get("category", 0) * s["category"],
                       f"You've joined {n} {label} event{'s' if n != 1 else ''}." if n > 1 else f"You've joined a {label} event before."))
    if peers >= MIN_PEERS_TO_MENTION:
        ranked.append((weights.get("peers", 0) * s["peers"], f"{peers} people who joined events you did are going."))
    if s["organizer"] > 0:
        ranked.append((weights.get("organizer", 0) * s["organizer"], f"You've joined an event by {c.organizer} before."))
    if s["venue"] > 0:
        ranked.append((weights.get("venue", 0) * s["venue"], f"You've been to {' '.join(c.venue.split())} before."))
    scarce = c.capacity > 0 and not c.full and c.spots_left <= max(3, c.capacity // 10)
    if c.capacity > 0 and s["popularity"] >= 0.5 and not c.full and not scarce:  # "only 2 left" says it better
        ranked.append((weights.get("popularity", 0) * s["popularity"], f"Filling up: {c.registered} of {c.capacity} spots taken."))
    if days <= 7:
        ranked.append((weights.get("soon", 0) * s["soon"], _starts_phrase(days * 24)))
    reasons = [text for _, text in sorted(ranked, key=lambda r: -r[0])][:3]
    if c.full:
        reasons.append("It's full, but you can join the waitlist.")
    elif scarce:
        reasons.append(f"Only {c.spots_left} spot{'s' if c.spots_left != 1 else ''} left.")
    if not reasons:
        reasons.append("Something new to try." if not cold else "Open for sign-ups.")
    return reasons


def _diversify(scored: list[tuple[Recommendation, Candidate]], limit: int) -> list[Recommendation]:
    """Best first, but each extra pick from a category already shown counts for a little less."""
    pool = list(scored)
    chosen: list[Recommendation] = []
    seen: Counter[str] = Counter()
    while pool and len(chosen) < limit:
        def key(pair):
            rec, c = pair
            return (rec.score * REPEAT_FACTOR ** seen[norm(c.category)], rec.score, -c.starts_at.timestamp(), -c.id)
        best = max(pool, key=key)
        pool.remove(best)
        chosen.append(best[0])
        seen[norm(best[1].category)] += 1
    return chosen
