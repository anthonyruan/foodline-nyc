"""Matching rules and offer safety checks. The AI model cannot override anything here."""

import math
from dataclasses import dataclass
from datetime import time

RADIUS_MILES = 3
WIDE_RADIUS_MILES = 6
PICKUP_MINUTES = 30
MINUTES_PER_MILE = 5
MAX_OFFERS = 5


@dataclass(frozen=True)
class Donation:
    food: str
    pounds: float
    nta: str
    deadline: time
    needs_refrigeration: bool


def miles_between(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    a = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 3959 * 2 * math.asin(math.sqrt(a))


def _minutes(value):
    if isinstance(value, str):
        value = time.fromisoformat(value)
    return value.hour * 60 + value.minute


def nearest(places, area, limit):
    """Copy places with a distance from the neighborhood, nearest first."""
    found = [{**p, "miles": miles_between(area["lat"], area["lng"], p["lat"], p["lng"])} for p in places]
    return sorted(found, key=lambda p: p["miles"])[:limit]


def find_pantries(donation, area, sites, now, exclude=()):
    """Return (ranked sites, {rejection reason: count}, radius used)."""
    for radius in (RADIUS_MILES, WIDE_RADIUS_MILES):
        ranked, rejected = [], {}
        for site in nearest(sites, area, len(sites)):
            if site["miles"] > radius or site["id"] in exclude:
                continue
            arrival = _minutes(now) + PICKUP_MINUTES + MINUTES_PER_MILE * site["miles"]
            if donation.needs_refrigeration and not site["has_refrigeration"]:
                problem = "no refrigeration"
            elif donation.pounds > site["capacity_lbs"]:
                problem = "not enough space"
            elif arrival > _minutes(site["accepts_until"]):
                problem = "closed by delivery time"
            elif arrival > _minutes(donation.deadline):
                problem = "cannot arrive before the deadline"
            else:
                need_part = 0.5 * site["need"] / 10
                distance_part = 0.5 * (1 - site["miles"] / radius)
                ranked.append({**site, "need_part": need_part, "distance_part": distance_part,
                               "score": need_part + distance_part})
                continue
            rejected[problem] = rejected.get(problem, 0) + 1
        if ranked:
            break
    return sorted(ranked, key=lambda s: -s["score"]), rejected, radius


class OfferError(Exception):
    """An offer broke a safety rule."""


class OfferDesk:
    """Simulated offers. This class has no way to contact a real pantry."""

    def __init__(self):
        self.offers = []
        self.skipped = []
        self._approved = None

    @property
    def used_ids(self):
        return {o["site_id"] for o in self.offers} | set(self.skipped)

    @property
    def limit_reached(self):
        return len(self.offers) >= MAX_OFFERS

    def skip(self, site):
        self.skipped.append(site["id"])

    def approve(self, site, message):
        """Record that the user approved this exact site and message."""
        self._approved = (site["id"], message)

    def send_offer(self, site, message):
        if self._approved != (site["id"], message):
            raise OfferError("The user has not approved this exact pantry and message.")
        if site["id"] in self.used_ids:
            raise OfferError("This pantry was already offered the donation or skipped.")
        if self.limit_reached:
            raise OfferError("The limit of 5 offers is reached.")
        self._approved = None
        offer = {"site_id": site["id"], "name": site["name"], "message": message,
                 "reply": site["reply"], "reason": site["decline_reason"]}
        self.offers.append(offer)
        return offer
