"""
Add Tier 1 + Tier 2 world 1967 coins to main collection.

Tier 1: Israel (Six-Day War), South Africa (Krugerrand + Silver Rand),
        Ireland (pre-decimal), France, Switzerland
Tier 2: Italy, Netherlands, Japan, Vatican
"""
import os
import sqlite3

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "comics.db")

# (country, denomination, design, variety, notes)
ROWS = [
    # ---- Tier 1: Israel ----
    ("Israel", "10 Lirot", "Western Wall / Six-Day War Victory", "Business Strike",
     "Bank of Israel commemorative for the reunification of Jerusalem after the June 1967 Six-Day War. "
     ".900 silver, dated JE 5727 (=1967). Issued in BU and Proof; the Proof is scarcer and worth 2-3x. "
     "The single most historically-loaded 1967 coin."),

    # ---- Tier 1: South Africa ----
    ("South Africa", "1 Rand", "Springbok", "Business Strike",
     ".800 silver, one of the last silver Rands. Two legend varieties exist for 1967: Afrikaans "
     "'SUID-AFRIKA' and English 'SOUTH AFRICA'. Both dated 1967. Collectors sometimes seek both."),
    ("South Africa", "Krugerrand", "Paul Kruger / Springbok", "Business Strike",
     "FIRST YEAR OF ISSUE for the Krugerrand — the coin that created the modern gold-bullion market. "
     "1 oz fine gold, 22kt (.9167), 33.93 g gross weight. 1967 has both BU (bullion) and Proof "
     "issues; Proof mintage ~10,000 and commands a large premium."),

    # ---- Tier 1: Ireland (pre-decimal, Percy Metcalfe animal series) ----
    ("Ireland", "1/2 Penny", "Sow with Piglets", "Business Strike",
     "Bronze. Percy Metcalfe 1928 animal series still current in 1967. Ireland decimalized 1971."),
    ("Ireland", "1 Penny", "Hen with Chicks", "Business Strike",
     "Bronze. Percy Metcalfe design."),
    ("Ireland", "3 Pence", "Hare", "Business Strike",
     "Cupro-nickel. Percy Metcalfe design. Final years of the pre-decimal 3d."),
    ("Ireland", "6 Pence", "Irish Wolfhound", "Business Strike",
     "Cupro-nickel. Percy Metcalfe design (Cú Faoil / Irish Wolfhound)."),
    ("Ireland", "1 Shilling", "Bull", "Business Strike",
     "Cupro-nickel. Percy Metcalfe design."),
    ("Ireland", "2 Shillings", "Salmon", "Business Strike",
     "Cupro-nickel. Florin denomination. Percy Metcalfe design."),
    ("Ireland", "Half Crown", "Horse", "Business Strike",
     "Cupro-nickel. Largest circulating pre-decimal Irish coin. Percy Metcalfe design (Irish hunter horse)."),

    # ---- Tier 1: France ----
    ("France", "5 Centimes", "Marianne", "Business Strike",
     "5th Republic circulation. Bronze/aluminum-bronze."),
    ("France", "10 Centimes", "Marianne", "Business Strike",
     "5th Republic circulation."),
    ("France", "20 Centimes", "Marianne", "Business Strike",
     "5th Republic circulation."),
    ("France", "1/2 Franc", "Sower (La Semeuse)", "Business Strike",
     "Nickel. Classic Sower design by Oscar Roty (originally 1897)."),
    ("France", "1 Franc", "Sower (La Semeuse)", "Business Strike",
     "Nickel. La Semeuse design."),
    ("France", "5 Francs", "Hercules", "Business Strike",
     ".900 silver, 25g crown. Hercules between Liberty and Equality — one of the great French designs, "
     "originally by Augustin Dupré (1795). Modern silver Hercules type struck 1959-1969. Landmark 1967 coin."),

    # ---- Tier 1: Switzerland ----
    ("Switzerland", "10 Rappen", "Libertas", "Business Strike",
     "Cupro-nickel. Long-running design (this type since 1879)."),
    ("Switzerland", "20 Rappen", "Libertas", "Business Strike",
     "Cupro-nickel."),
    ("Switzerland", "1/2 Franc", "Standing Helvetia", "Business Strike",
     ".835 silver. 1967 is the LAST YEAR OF SILVER for the 1/2 Fr — debased to cupro-nickel in 1968."),
    ("Switzerland", "1 Franc", "Standing Helvetia", "Business Strike",
     ".835 silver. 1967 is the LAST YEAR OF SILVER for the 1 Fr — debased to cupro-nickel in 1968."),
    ("Switzerland", "2 Francs", "Standing Helvetia", "Business Strike",
     ".835 silver. 1967 is the LAST YEAR OF SILVER for the 2 Fr — debased to cupro-nickel in 1968."),
    ("Switzerland", "5 Francs", "Alpine Herdsman", "Business Strike",
     ".835 silver crown, 15g. Alpine Herdsman ('Alphirt') design by Paul Burkhard. "
     "1967 is the LAST YEAR of the silver 5 Fr — replaced with cupro-nickel in 1968."),

    # ---- Tier 2: Italy ----
    ("Italy", "5 Lire", "Dolphin", "Business Strike",
     "Aluminum. Small circulating denomination."),
    ("Italy", "10 Lire", "Plough (Aratro)", "Business Strike",
     "Aluminum."),
    ("Italy", "20 Lire", "Ear of Wheat (Spiga)", "Business Strike",
     "Aluminum-bronze."),
    ("Italy", "50 Lire", "Vulcan", "Business Strike",
     "Stainless steel. Vulcan (Vulcano) at his forge — Giuseppe Romagnoli design."),
    ("Italy", "100 Lire", "Minerva", "Business Strike",
     "Stainless steel. Standing Minerva design by Giuseppe Romagnoli."),
    ("Italy", "500 Lire", "Caravelle", "Business Strike",
     ".835 silver, 11g. Three caravels (Columbus's ships) reverse — designed by Guido Veroi. "
     "Long-running silver crown type (1958-2001). Standout Italian silver coin of the era."),

    # ---- Tier 2: Netherlands ----
    ("Netherlands", "10 Cent", "Queen Juliana", "Business Strike",
     "Nickel."),
    ("Netherlands", "25 Cent", "Queen Juliana", "Business Strike",
     "Nickel."),
    ("Netherlands", "1 Gulden", "Queen Juliana", "Business Strike",
     ".720 silver, 6.5g. 1967 is the LAST YEAR OF SILVER for the Gulden — replaced with nickel in 1968."),
    ("Netherlands", "2 1/2 Gulden", "Queen Juliana Rijksdaalder", "Business Strike",
     ".720 silver, 15g crown. 1967 is the LAST YEAR OF SILVER for the Rijksdaalder — replaced with "
     "nickel in 1969. Landmark Dutch coin of the era."),

    # ---- Tier 2: Japan (Shōwa 42) ----
    ("Japan", "5 Yen", "Rice ear and Gear (holed)", "Business Strike",
     "Brass with center hole. Dated Shōwa 42 (year 42 of Shōwa reign = 1967)."),
    ("Japan", "10 Yen", "Phoenix Hall of Byōdō-in", "Business Strike",
     "Bronze. Reverse depicts the Phoenix Hall of the Byōdō-in temple at Uji. Dated Shōwa 42."),
    ("Japan", "50 Yen", "Chrysanthemum (holed)", "Business Strike",
     "Cupro-nickel with center hole. Dated Shōwa 42."),
    ("Japan", "100 Yen", "Cherry Blossoms", "Business Strike",
     "Cupro-nickel. Cherry blossom (sakura) reverse. Dated Shōwa 42."),

    # ---- Tier 2: Vatican (Pope Paul VI, Anno V) ----
    ("Vatican", "1 Lira", "Paul VI Anno V", "Business Strike",
     "Aluminum. Part of the annual 8-coin Vatican set, Anno V (5th year of Pope Paul VI's pontificate)."),
    ("Vatican", "2 Lire", "Paul VI Anno V", "Business Strike",
     "Aluminum."),
    ("Vatican", "5 Lire", "Paul VI Anno V", "Business Strike",
     "Aluminum."),
    ("Vatican", "10 Lire", "Paul VI Anno V", "Business Strike",
     "Aluminum."),
    ("Vatican", "20 Lire", "Paul VI Anno V", "Business Strike",
     "Aluminum-bronze."),
    ("Vatican", "50 Lire", "Paul VI Anno V", "Business Strike",
     "Stainless steel."),
    ("Vatican", "100 Lire", "Paul VI Anno V", "Business Strike",
     "Stainless steel."),
    ("Vatican", "500 Lire", "Paul VI Anno V", "Business Strike",
     ".835 silver, 11g crown. The showpiece of the annual Vatican set."),
]


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    try:
        added = 0
        skipped = 0
        for country, denom, design, variety, notes in ROWS:
            existing = con.execute(
                "SELECT id FROM coins WHERE collection='main' AND country=? AND denomination=? "
                "AND design=? AND variety=?",
                (country, denom, design, variety),
            ).fetchone()
            if existing:
                skipped += 1
                continue
            con.execute(
                "INSERT INTO coins (country, denomination, design, year, variety, notes, collection) "
                "VALUES (?, ?, ?, 1967, ?, ?, 'main')",
                (country, denom, design, variety, notes),
            )
            added += 1
        con.commit()
        print(f"Added {added} rows, skipped {skipped} existing.")
        # Print country totals
        rows = con.execute(
            "SELECT country, COUNT(*) n FROM coins WHERE collection='main' "
            "GROUP BY country ORDER BY n DESC, country"
        ).fetchall()
        print()
        for r in rows:
            print(f"  {r['country']:15} {r['n']} rows")
        print()
        print("Total:", con.execute("SELECT COUNT(*) FROM coins WHERE collection='main'").fetchone()[0])
    finally:
        con.close()


if __name__ == "__main__":
    main()
