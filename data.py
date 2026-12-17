"""Load pantry, neighborhood and market data. Live NYC APIs first, CSV backup second."""

import csv
import json
import random
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
NEED_URL = "https://data.cityofnewyork.us/resource/4kc9-zrs2.json?year=2025&$limit=500"
MARKETS_URL = "https://data.cityofnewyork.us/resource/8vwk-6iz2.json?year=2026&$limit=500"

# The address and the map location of these EPA records are over 1 mile apart
# (checked with NYC GeoSearch on 2026-12-16), so any distance shown would be wrong.
CONFLICTING_IDS = {"FB5822", "FB5767"}


def _read_csv(name):
    with open(DATA_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _get_json(url):
    with urllib.request.urlopen(url, timeout=8) as response:
        return json.load(response)


def _in_nyc(lat, lng):
    return 40.4 <= lat <= 41.0 and -74.3 <= lng <= -73.6


def _coords(row, lat_key, lng_key):
    """Return (lat, lng), or None when missing or outside NYC."""
    try:
        lat, lng = float(row[lat_key]), float(row[lng_key])
    except (KeyError, TypeError, ValueError):
        return None
    return (lat, lng) if _in_nyc(lat, lng) else None


def load_neighborhoods():
    """Return ({nta_code: neighborhood}, is_live). Need scores come from the live API."""
    areas = {}
    for row in _read_csv("nyc_need_by_neighborhood.csv"):
        spot = _coords(row, "Latitude (inside neighborhood)", "Longitude (inside neighborhood)")
        if spot:
            areas[row["NTA Code"]] = {
                "nta": row["NTA Code"],
                "name": row["Neighborhood"],
                "borough": row["Borough"],
                "need": float(row["Need Score 2025 (1-10)"]),
                "lat": spot[0],
                "lng": spot[1],
            }
    try:
        live = {r["nta"]: float(r["weighted_score"]) for r in _get_json(NEED_URL) if r.get("weighted_score")}
    except (OSError, ValueError, KeyError, TypeError):
        return areas, False
    if not live:
        return areas, False
    for nta, area in areas.items():
        area["need"] = live.get(nta, area["need"])
    return areas, True


def _pantry_rows():
    """EPA rows with a usable location."""
    return [
        row
        for row in _read_csv("epa_pantries_soup_kitchens_nyc.csv")
        if row["Location Check"] == "OK"
        and row["Unique Identifier"] not in CONFLICTING_IDS
        and _coords(row, "Latitude", "Longitude")
    ]


def load_donation_rows():
    """Usable EPA rows marked as accepting food donations, with a need rank."""
    return [
        row
        for row in _pantry_rows()
        if row["Accepts Food Donations?"] == "Yes"
        and row["2025 Need Rank"].strip()
    ]


def load_sites(areas):
    """Group donation rows by address, so a decline never leads to the same building."""
    groups = {}
    for row in load_donation_rows():
        groups.setdefault((row["Address"], row["Zip Code"]), []).append(row)
    simulated = json.loads((DATA_DIR / "simulated_pantries.json").read_text())
    sites = []
    for (address, zip_code), rows in groups.items():
        first = rows[0]
        site_id = min(r["Unique Identifier"] for r in rows)
        area = areas.get(first["NTA Code"])
        sites.append(
            {
                "id": site_id,
                "name": first["Name"],
                "all_names": sorted({r["Name"] for r in rows}),
                "address": f"{address}, {first['City']}, NY {zip_code}",
                "neighborhood": first["Neighborhood"],
                "need": area["need"] if area else float(first["2025 Need Score (1-10)"]),
                "lat": float(first["Latitude"]),
                "lng": float(first["Longitude"]),
                **simulated[site_id],
            }
        )
    return sites


def load_all_pantries():
    """Every EPA pantry or soup kitchen with a checked location, for people looking for food."""
    seen = {}
    for row in _pantry_rows():
        seen.setdefault(
            (row["Address"], row["Zip Code"]),
            {"name": row["Name"], "address": f"{row['Address']}, {row['Zip Code']}",
             "lat": float(row["Latitude"]), "lng": float(row["Longitude"])},
        )
    return list(seen.values())


def load_markets():
    """Return (farmers markets that accept EBT, is_live)."""
    try:
        rows, live = _get_json(MARKETS_URL), True
        if not rows:
            raise ValueError("empty response")
        keys = ("marketname", "streetaddress", "daysoperation", "hoursoperations",
                "accepts_ebt", "open_year_round", "latitude", "longitude")
    except (OSError, ValueError):
        rows, live = _read_csv("nyc_farmers_markets_2026.csv"), False
        keys = ("Market Name", "Street Address", "Days of Operation", "Hours of Operations",
                "Accepts EBT", "Open Year-Round", "Latitude", "Longitude")
    name, street, days, hours, ebt, year_round, lat, lng = keys
    markets = []
    for row in rows:
        spot = _coords(row, lat, lng)
        if spot and str(row.get(ebt, "")).lower().startswith("yes"):
            markets.append(
                {"name": row.get(name, ""), "address": row.get(street, ""), "days": row.get(days, ""),
                 "hours": row.get(hours, ""), "lat": spot[0], "lng": spot[1],
                 "year_round": str(row.get(year_round, "")).lower().startswith("yes")}
            )
    return markets, live


def build_simulated():
    """Write made-up refrigeration, capacity, hours and replies. The seed keeps them stable."""
    rng = random.Random(16)
    reasons = ["We have no volunteers tonight.", "Our shelves are full this week.", "Our fridge is full tonight."]
    names = {}
    for row in load_donation_rows():
        names.setdefault((row["Address"], row["Zip Code"]), []).append((row["Unique Identifier"], row["Name"]))
    result = {}
    for rows in names.values():
        site_id = min(r[0] for r in rows)
        declines = rng.random() < 0.3
        result[site_id] = {
            "has_refrigeration": rng.random() < 0.7,
            "capacity_lbs": rng.choice([50, 75, 100, 150, 250]),
            "accepts_until": rng.choice(["18:30", "19:00", "20:00", "21:00"]),
            "reply": "decline" if declines else "accept",
            "decline_reason": rng.choice(reasons) if declines else "",
        }
        # Main demo: the first pantry declines and the second one accepts.
        all_names = " ".join(r[1] for r in rows)
        demo = {"has_refrigeration": True, "capacity_lbs": 100, "accepts_until": "21:00"}
        if "Coney Island Lighthouse" in all_names:
            result[site_id] = {**demo, "reply": "decline", "decline_reason": "Our fridge is full tonight."}
        elif "Shorefront Jewish" in all_names:
            result[site_id] = {**demo, "reply": "accept", "decline_reason": ""}
    (DATA_DIR / "simulated_pantries.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    build_simulated()
