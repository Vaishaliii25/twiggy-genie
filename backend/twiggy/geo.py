"""Delivery time = preparation + travel from the restaurant to the user's address."""

from math import asin, cos, radians, sin, sqrt

CITIES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
_CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
}

ROAD_FACTOR = 1.3  # straight line to road distance
SPEED_KMPH = 25


def canonical_city(name: str) -> str | None:
    key = name.strip().lower()
    return _CITY_ALIASES.get(key) or next((c for c in CITIES if c.lower() == key), None)


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    h = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    return round(distance_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR / SPEED_KMPH * 60)
