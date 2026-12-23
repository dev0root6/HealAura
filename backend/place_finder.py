"""Find a named place on OpenStreetMap. Free, no key.

Only the place name and city are sent, never what the person said about it.
Nominatim allows one request a second, so calls queue up here. Photon, which
uses the same map data, is asked when Nominatim doesn't respond.
"""

import asyncio
import logging
import os
import time as _time
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
PHOTON_URL = os.getenv("PHOTON_URL", "https://photon.komoot.io")
# Nominatim refuses clients that don't name themselves.
USER_AGENT = os.getenv("PLACE_SEARCH_USER_AGENT", "student-journal-app/1.0")
HOME_COUNTRY = os.getenv("PLACE_HOME_COUNTRY", "in")  # searched first
TIMEOUT = 5.0

_lock = asyncio.Lock()
_last_call = 0.0


def _area(address: dict, name: str) -> Optional[str]:
    """A short "Chennai, Tamil Nadu" to tell apart places that share a name."""
    town = next(
        (address[k] for k in ("city", "town", "village", "municipality", "county", "state_district", "district") if address.get(k)),
        None,
    )
    country = address.get("country")
    code = (address.get("country_code") or address.get("countrycode") or "").lower()
    parts = [town, address.get("state") if code == HOME_COUNTRY else country]
    kept = list(dict.fromkeys(p for p in parts if p and p != name))
    return ", ".join(kept) or country


async def _nominatim(client: httpx.AsyncClient, query: str, country: Optional[str]) -> Optional[dict]:
    global _last_call
    params = {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 1}
    if country:
        params["countrycodes"] = country
    async with _lock:
        await asyncio.sleep(max(0.0, _last_call + 1.05 - _time.monotonic()))
        _last_call = _time.monotonic()
        resp = await client.get(f"{NOMINATIM_URL}/search", params=params)
    resp.raise_for_status()
    found = resp.json()
    if not found:
        return None
    top = found[0]
    name = top.get("name") or top["display_name"].split(",")[0]
    return {
        "name": name, "area": _area(top.get("address", {}), name),
        "lat": float(top["lat"]), "lon": float(top["lon"]),
        "osm_ref": f"{top['osm_type'][0].upper()}{top['osm_id']}",
    }


async def _photon(client: httpx.AsyncClient, query: str) -> Optional[dict]:
    resp = await client.get(f"{PHOTON_URL}/api/", params={"q": query, "limit": 1, "lang": "en"})
    resp.raise_for_status()
    found = resp.json().get("features")
    if not found:
        return None
    info, (lon, lat) = found[0]["properties"], found[0]["geometry"]["coordinates"]
    name = info.get("name") or query
    return {
        "name": name, "area": _area(info, name), "lat": float(lat), "lon": float(lon),
        "osm_ref": f"{info['osm_type']}{info['osm_id']}",
    }


async def find(name: str, area: Optional[str]) -> Optional[dict]:
    """The best match, or None. Never raises: a place can be kept without a pin."""
    found = await _search(name, area)
    if found and name.lower() not in found["name"].lower() and found["name"].lower() not in name.lower():
        # The map uses another name (Ooty is Udhagamandalam). Keep theirs and show the
        # map's beside it, so a wrong match is noticed before it's saved.
        found["area"] = ", ".join(p for p in (found["name"], found["area"]) if p)
        found["name"] = name
    return found


async def _search(name: str, area: Optional[str]) -> Optional[dict]:
    if area and area.lower() == name.lower():
        area = None
    query = f"{name}, {area}" if area else name
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en"}
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=headers) as client:
        try:
            found = await _nominatim(client, query, HOME_COUNTRY) or await _nominatim(client, query, None)
            if not found and area:  # the city may have been misheard; the reply names the one found
                found = await _nominatim(client, name, HOME_COUNTRY)
            return found
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
            logger.warning("Nominatim failed (%s), trying Photon", type(exc).__name__)
        try:
            return await _photon(client, query)
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
            logger.warning("Place search failed: %s", type(exc).__name__)
            return None
