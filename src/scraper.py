"""
Listing source.

This module defines the interface AutoDealz's real scraper (riyasewana.com /
ikman.lk, via requests + BeautifulSoup or Playwright) plugs into. The scraping
implementation itself isn't the interesting part of this project - the graph
orchestration is - so this ships with a realistic sample-data generator that
mimics real listing structure, and a clearly marked seam for the live scraper.

To go live: replace `fetch_listings()` with your existing riyasewana/ikman
scraping code. Everything downstream (dedup, scoring, dispatch) is unchanged.
"""

import hashlib
from src.state import Listing

# Sample listings mimicking real riyasewana/ikman structure, used so this
# project runs end-to-end without network access to Sri Lankan listing sites.
_SAMPLE_RAW_LISTINGS = [
    {
        "source": "riyasewana",
        "title": "Toyota GT86 2015 for sale",
        "price_lkr": 11800000,
        "year": 2015,
        "mileage_km": 62000,
        "location": "Colombo",
        "url": "https://riyasewana.com/example/gt86-2015-001",
        "raw_description": (
            "Toyota GT86 2015, RWD, manual, full option, accident free, "
            "one owner, service history available. Genuine reason for sale."
        ),
    },
    {
        "source": "ikman",
        "title": "Nissan 370Z 2013",
        "price_lkr": 15500000,
        "year": 2013,
        "mileage_km": 48000,
        "location": "Gampaha",
        "url": "https://ikman.lk/example/370z-2013-002",
        "raw_description": (
            "Nissan 370Z, low mileage, unregistered, brand new import, "
            "leather interior, no accidents."
        ),
    },
    {
        "source": "riyasewana",
        "title": "Mazda MX-5 2016 automatic",
        "price_lkr": 9200000,
        "year": 2016,
        "mileage_km": 71000,
        "location": "Kandy",
        "url": "https://riyasewana.com/example/mx5-2016-003",
        "raw_description": (
            "Mazda MX-5 soft top, automatic, minor scratches on bumper, "
            "AC needs regassing, price negotiable, quick sale needed."
        ),
    },
    {
        "source": "ikman",
        "title": "Toyota GT86 2014 damaged",
        "price_lkr": 7500000,
        "year": 2014,
        "mileage_km": 89000,
        "location": "Negombo",
        "url": "https://ikman.lk/example/gt86-2014-004",
        "raw_description": (
            "GT86 for sale, front bumper damage, engine light on, "
            "sold as-is, cash buyers only."
        ),
    },
]


def _make_listing_id(source: str, url: str) -> str:
    """Stable id derived from source+url, used as the dedup key."""
    return hashlib.sha256(f"{source}:{url}".encode()).hexdigest()[:16]


def fetch_listings() -> list[Listing]:
    """
    Fetch current listings from configured sources.

    LIVE SWAP POINT: replace this body with your riyasewana/ikman scraping
    logic. Must return a list of dicts matching the Listing TypedDict.
    """
    listings: list[Listing] = []
    for raw in _SAMPLE_RAW_LISTINGS:
        listing: Listing = {
            "listing_id": _make_listing_id(raw["source"], raw["url"]),
            **raw,
        }
        listings.append(listing)
    return listings
