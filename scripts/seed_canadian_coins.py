"""
Seed the six 1967 Canadian Centennial circulation coins.

All six reverses were designed by Alex Colville (Sackville, NB) — a one-year
commemorative wildlife series marking Canada's Centennial of Confederation
(1867–1967). All struck at the Royal Canadian Mint, Ottawa. Obverse: Arnold
Machin's Elizabeth II portrait.

Specs verified against multiple sources (Royal Canadian Mint, NGC, PCGS,
coinsandcanada.com) via web research 2026-08-13.

Note: The 10¢ and 25¢ were struck in 800 fine silver early in 1967, then
switched to 500 fine silver later in the year as rising silver prices squeezed
mint margins. This seed uses the 80% variant as the primary catalog entry
and notes the 50% variant in the notes field. The 50¢ and $1 stayed 800
silver throughout 1967. The 1¢ is bronze; the 5¢ is pure nickel.
"""
import os
import sqlite3
from typing import Dict

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "comics.db")

CANADA_1967 = [
    {
        "denomination": "1 Cent",
        "design": "Rock Dove",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "98% copper, 1.75% tin, 0.25% zinc",
        "weight_g": 3.24,
        "diameter_mm": 19.05,
        "edge": "Plain",
        "notes": "Alex Colville Centennial reverse (Rock Dove / mourning dove). "
                 "Bronze; color designations RD/RB/BN apply when slabbed.",
    },
    {
        "denomination": "5 Cents",
        "design": "Hare",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "99.9% nickel",
        "weight_g": 4.54,
        "diameter_mm": 21.3,
        "edge": "Plain",
        "notes": "Alex Colville Centennial reverse (snowshoe hare / 'rabbit'). "
                 "Magnetic.",
    },
    {
        "denomination": "10 Cents",
        "design": "Mackerel",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "80% silver, 20% copper",
        "weight_g": 2.33,
        "diameter_mm": 18.03,
        "edge": "Reeded",
        "notes": "Alex Colville Centennial reverse (Atlantic mackerel). "
                 "Struck in 80% silver early 1967, then 50% silver later "
                 "in the year — the two variants are visually identical but "
                 "distinguishable by specific gravity or XRF; PCGS/NGC will "
                 "label the 50% variant separately.",
    },
    {
        "denomination": "25 Cents",
        "design": "Bobcat",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "80% silver, 20% copper",
        "weight_g": 5.83,
        "diameter_mm": 23.88,
        "edge": "Reeded",
        "notes": "Alex Colville Centennial reverse (bobcat / Canada lynx). "
                 "Struck in 80% silver early 1967, then 50% silver later "
                 "in the year — same story as the dime.",
    },
    {
        "denomination": "50 Cents",
        "design": "Howling Wolf",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "80% silver, 20% copper",
        "weight_g": 11.66,
        "diameter_mm": 29.72,
        "edge": "Reeded",
        "notes": "Alex Colville Centennial reverse (howling timber wolf). "
                 "800 silver throughout 1967 (no mid-year composition change).",
    },
    {
        "denomination": "1 Dollar",
        "design": "Flying Goose",
        "year": 1967,
        "country": "Canada",
        "variety": "Business Strike",
        "composition": "80% silver, 20% copper",
        "weight_g": 23.33,
        "diameter_mm": 36.06,
        "edge": "Reeded",
        "notes": "Alex Colville Centennial reverse (Canada goose in flight). "
                 "800 silver. The 'Goose Dollar' — one-year-only replacement "
                 "for the Voyageur design.",
    },
]


# Prooflike (PL) variants — same physical coin as business strike, but struck
# on selected planchets with polished dies and sold to collectors in the 1967
# Prooflike Set. PCGS/NGC use PL grades (often with CAM/DCAM cameo modifier).
# The Prooflike Set contained the 6 circulating denominations only (no gold).
_PL_NOTES_SUFFIX = (
    " From the 1967 Prooflike Set — RCM's collector product, struck with "
    "polished dies on selected planchets. Not a true proof; PCGS/NGC grade "
    "as PL##, often with CAM or DCAM cameo modifiers."
)

# Specimen (SP) variants — a step above Prooflike. From the 1967 Specimen Set
# (Canada's first true "proof-quality" set), which also uniquely contained
# the $20 gold Centennial coin — the only $20 gold coin ever issued by
# Canada. 334,288 seven-coin sets sold.
_SP_NOTES_SUFFIX = (
    " From the 1967 Specimen Set — Canada's first proof-quality collector "
    "set, sold as a 7-coin case with the $20 gold Centennial. PCGS/NGC "
    "grade as SP##."
)


def _clone(base: Dict, **overrides) -> Dict:
    d = dict(base)
    d.update(overrides)
    return d


# Generate PL and SP variants from the 6 base business-strike entries.
CANADA_1967 = list(CANADA_1967)  # freeze the original before extending
for base in CANADA_1967[:6]:
    CANADA_1967.append(_clone(
        base,
        variety="Prooflike",
        notes=(base["notes"] or "") + _PL_NOTES_SUFFIX,
    ))
    CANADA_1967.append(_clone(
        base,
        variety="Specimen",
        notes=(base["notes"] or "") + _SP_NOTES_SUFFIX,
    ))


# The $20 gold Centennial — Canada's only $20 gold coin ever, issued only
# inside the 1967 Specimen Set. Designer: Thomas Shingles; reverse: Canada's
# Coat of Arms with 'A mari usque ad mare'.
CANADA_1967.append({
    "denomination": "20 Dollars",
    # eBay sellers title this coin "Confederation" / "$20 Gold". Using
    # "Confederation Gold" so the search query includes "Gold" (critical
    # for separating the 1967 gold from the 2017 silver-with-gold-plating
    # reissue that dominates results otherwise). The design filter checks
    # the last stem, so "gold" must appear in the listing title. The
    # actual reverse device is the Coat of Arms; noted below.
    "design": "Confederation Gold",
    "year": 1967,
    "country": "Canada",
    "variety": "Specimen",
    "composition": "90% gold, 10% copper (.900 fine, ~21.6 kt)",
    "weight_g": 18.273,
    "diameter_mm": 27.10,
    "edge": "Reeded",
    "notes": "Canada's first (and still only) $20 gold coin. Contains "
             ".5288 troy oz of gold. Issued exclusively inside the 1967 "
             "Specimen Set (334,288 sets sold). Reverse: Coat of Arms with "
             "'A mari usque ad mare' (From Sea to Sea). Obverse: Machin "
             "portrait of Elizabeth II.",
})


def seed():
    if not os.path.exists(DB_PATH):
        raise SystemExit(
            f"{DB_PATH} not found. Run `python -m book_catalog` or the "
            "seed_coins.py script first to create the schema."
        )

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    added = 0
    skipped = 0
    for coin in CANADA_1967:
        existing = conn.execute(
            "SELECT 1 FROM coins WHERE country = ? AND year = ? "
            "AND denomination = ? AND variety = ?",
            (coin["country"], coin["year"], coin["denomination"], coin["variety"]),
        ).fetchone()
        if existing:
            skipped += 1
            continue
        cols = ", ".join(coin.keys())
        placeholders = ", ".join(["?"] * len(coin))
        conn.execute(
            f"INSERT INTO coins ({cols}) VALUES ({placeholders})",
            tuple(coin.values()),
        )
        added += 1
    conn.commit()
    conn.close()
    print(f"Seed complete: {added} Canadian coins added, {skipped} already existed.")


if __name__ == "__main__":
    seed()
