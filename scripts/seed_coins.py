"""
Create the coins table if it doesn't exist and seed the 1967 US set.

Specs verified against Wikipedia (Lincoln cent, Jefferson nickel, Roosevelt
dime, Washington quarter, Kennedy half dollar, and Special Mint Set articles).

1967 was inside the 1965-1967 mint-mark moratorium — no P/D/S marks appear on
any 1967 coinage including SMS. Coins were struck at Philadelphia, Denver, and
San Francisco but are indistinguishable by origin; catalogs use one entry per
denomination for business strikes and one per denomination for SMS.
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "comics.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS coins (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    denomination   TEXT NOT NULL,
    design         TEXT,
    year           INTEGER NOT NULL,
    mint_mark      TEXT,
    country        TEXT NOT NULL DEFAULT 'US',
    variety        TEXT NOT NULL,        -- 'Business Strike' or 'SMS'
    composition    TEXT,
    weight_g       REAL,
    diameter_mm    REAL,
    edge           TEXT,
    notes          TEXT,
    image          TEXT,
    owned          INTEGER NOT NULL DEFAULT 0,
    value_low      REAL,
    value_median   REAL,
    value_count    INTEGER,
    value_updated  TEXT,
    purchase_price REAL,
    purchase_date  TEXT,
    purchase_notes TEXT,
    owned_grade_str TEXT,
    created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_coins_denom   ON coins(denomination);
CREATE INDEX IF NOT EXISTS idx_coins_variety ON coins(variety);
CREATE INDEX IF NOT EXISTS idx_coins_owned   ON coins(owned);

CREATE TRIGGER IF NOT EXISTS coins_updated_at
AFTER UPDATE ON coins
BEGIN
    UPDATE coins SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;
"""

# Business-strike specs from Wikipedia.
# Nickel weight (5.00 g) is the long-standing standard since 1866 — not called
# out year-specifically in the Wikipedia snippet fetched, but stable.
BUSINESS_STRIKES = [
    dict(
        denomination="Cent",
        design="Lincoln",
        composition="95% Cu, 5% Zn (with trace tin)",
        weight_g=3.11,
        diameter_mm=19.05,
        edge="Plain",
        notes="Bronze composition (1962-1982). Reverse: Lincoln Memorial.",
    ),
    dict(
        denomination="Nickel",
        design="Jefferson",
        composition="75% Cu, 25% Ni",
        weight_g=5.00,
        diameter_mm=21.21,
        edge="Plain",
        notes="Standard Jefferson design (Felix Schlag obverse, Monticello reverse).",
    ),
    dict(
        denomination="Dime",
        design="Roosevelt",
        composition="Clad: 75% Cu / 25% Ni outer over pure Cu core",
        weight_g=2.268,
        diameter_mm=17.91,
        edge="Reeded",
        notes="First-generation clad composition (silver dropped by Coinage Act of 1965).",
    ),
    dict(
        denomination="Quarter",
        design="Washington",
        composition="Clad: 75% Cu / 25% Ni outer over pure Cu core",
        weight_g=5.67,
        diameter_mm=24.3,
        edge="Reeded",
        notes="First-generation clad composition (silver dropped by Coinage Act of 1965).",
    ),
    dict(
        denomination="Half Dollar",
        design="Kennedy",
        composition="40% silver: outer 80% Ag / 20% Cu over inner 21% Ag / 79% Cu",
        weight_g=11.50,
        diameter_mm=30.6,
        edge="Reeded",
        notes="40% silver composition (1965-1970). Kennedy commemorative design.",
    ),
]


def row_for(spec, variety):
    return dict(
        denomination=spec["denomination"],
        design=spec["design"],
        year=1967,
        mint_mark=None,      # 1965-1967 moratorium — no mint marks on any strike
        variety=variety,
        composition=spec["composition"],
        weight_g=spec["weight_g"],
        diameter_mm=spec["diameter_mm"],
        edge=spec["edge"],
        notes=spec["notes"] + (
            "  Special Mint Set specimen — satin finish, struck at San Francisco, "
            "no mint mark. 1967 SMS mintage: 1,863,344 sets."
            if variety == "SMS" else ""
        ),
    )


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    existing = conn.execute("SELECT COUNT(*) FROM coins").fetchone()[0]
    if existing:
        print(f"coins table already has {existing} rows — no seeding done.")
        conn.close()
        return

    rows = []
    for spec in BUSINESS_STRIKES:
        rows.append(row_for(spec, "Business Strike"))
        rows.append(row_for(spec, "SMS"))

    for r in rows:
        conn.execute(
            """INSERT INTO coins
               (denomination, design, year, mint_mark, variety,
                composition, weight_g, diameter_mm, edge, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (r["denomination"], r["design"], r["year"], r["mint_mark"],
             r["variety"], r["composition"], r["weight_g"], r["diameter_mm"],
             r["edge"], r["notes"]),
        )
    conn.commit()

    print(f"Seeded {len(rows)} coins:")
    for c in conn.execute(
        "SELECT id, denomination, design, variety FROM coins ORDER BY id"
    ):
        print(f"  [{c['id']:3}] {c['denomination']:12}  {c['design']:12}  {c['variety']}")
    conn.close()


if __name__ == "__main__":
    main()
