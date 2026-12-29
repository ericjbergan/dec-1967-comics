import os
import re
import sqlite3
import statistics
from datetime import date
from flask import Flask, request, jsonify, render_template, send_from_directory, abort

from ebay_api import eBayComicSearch, eBayCoinSearch

try:
    from ebay_credentials import EBAY_PRODUCTION_APP_ID, EBAY_PRODUCTION_CERT_ID
    if EBAY_PRODUCTION_APP_ID and EBAY_PRODUCTION_CERT_ID:
        _ebay_client = eBayComicSearch(
            EBAY_PRODUCTION_APP_ID, EBAY_PRODUCTION_CERT_ID, sandbox=False
        )
        _ebay_coin_client = eBayCoinSearch(
            EBAY_PRODUCTION_APP_ID, EBAY_PRODUCTION_CERT_ID, sandbox=False
        )
    else:
        _ebay_client = None
        _ebay_coin_client = None
except ImportError:
    _ebay_client = None
    _ebay_coin_client = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "comics.db")
COVERS_DIR = os.path.join(BASE_DIR, "covers")
COIN_IMAGES_DIR = os.path.join(BASE_DIR, "coin-images")

app = Flask(__name__, template_folder="templates")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS comics (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                publisher      TEXT NOT NULL,
                title          TEXT NOT NULL,
                series_year    INTEGER,
                issue_number   TEXT,
                cover_date     TEXT DEFAULT 'December 1967',
                on_sale_date   TEXT,
                price          TEXT,
                page_count     REAL,
                cover_image    TEXT,
                writer         TEXT,
                artist         TEXT,
                cover_artist   TEXT,
                editor         TEXT,
                story_titles   TEXT,
                characters     TEXT,
                synopsis       TEXT,
                notes          TEXT,
                owned          INTEGER NOT NULL DEFAULT 0,
                value_low      REAL,
                value_median   REAL,
                value_count    INTEGER,
                value_updated  TEXT,
                created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_comics_publisher ON comics(publisher COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_comics_title     ON comics(title COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_comics_owned     ON comics(owned);

            CREATE TRIGGER IF NOT EXISTS comics_updated_at
            AFTER UPDATE ON comics
            BEGIN
                UPDATE comics SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
            END;

            -- Append-only price history: one row per search that produced
            -- listings. Used to compute a historical baseline so we can flag
            -- current listings as "good deals" relative to what we've seen.
            CREATE TABLE IF NOT EXISTS comics_value_history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                comic_id    INTEGER NOT NULL,
                checked_at  TEXT NOT NULL,
                low         REAL,
                median      REAL,
                count       INTEGER,
                FOREIGN KEY (comic_id) REFERENCES comics(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_cvh_comic ON comics_value_history(comic_id, checked_at DESC);

            CREATE TABLE IF NOT EXISTS coins_value_history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id     INTEGER NOT NULL,
                checked_at  TEXT NOT NULL,
                low         REAL,
                median      REAL,
                count       INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_covh_coin ON coins_value_history(coin_id, checked_at DESC);
        """)
        _add_columns_if_missing(conn, "coins", [
            ("purchase_price",   "REAL"),
            ("purchase_date",    "TEXT"),
            ("purchase_notes",   "TEXT"),
            ("owned_grade_str",  "TEXT"),
            ("country",          "TEXT NOT NULL DEFAULT 'US'"),
            # Which sub-catalog a coin belongs to. 'main' = the 1967 set,
            # 'miranda' / 'maia' = the daughters' birth-year collections
            # (1999 and 2003). One tab per collection in the UI.
            ("collection",       "TEXT NOT NULL DEFAULT 'main'"),
            # Per-coin override for the eBay search query string. When set,
            # used verbatim in place of the auto-generated query — necessary
            # for oddball items (multi-coin sets, foreign commemoratives)
            # whose auto query doesn't match real seller listing titles.
            ("ebay_query",       "TEXT"),
            # Hand-entered prices from completed sales. Refreshes never touch
            # these; the printout shows them in place of the live value.
            ("sold_low",         "REAL"),
            ("sold_high",        "REAL"),
            ("sold_notes",       "TEXT"),
        ])
        conn.execute("CREATE INDEX IF NOT EXISTS idx_coins_collection ON coins(collection)")


def _add_columns_if_missing(conn, table: str, columns: list) -> None:
    """SQLite has no ADD COLUMN IF NOT EXISTS, so introspect the schema
    and only add columns that aren't already there. Idempotent."""
    existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, coltype in columns:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {coltype}")


# --- historical baseline helpers ------------------------------------------

# How many past searches count toward the baseline (older rows are ignored
# because market prices drift). Excludes rows from today so a fresh search
# doesn't fight itself.
_HISTORY_WINDOW = 10
_MIN_HISTORY_POINTS = 2


def _historical_median(conn, table: str, id_col: str, entity_id: int):
    """Median of the `median` column over the last _HISTORY_WINDOW searches
    for this entity, excluding today. Returns None if there isn't enough
    history to trust a comparison (< _MIN_HISTORY_POINTS)."""
    today = date.today().isoformat()
    rows = conn.execute(
        f"SELECT median FROM {table} "
        f"WHERE {id_col} = ? AND median IS NOT NULL AND checked_at < ? "
        f"ORDER BY checked_at DESC LIMIT ?",
        (entity_id, today, _HISTORY_WINDOW),
    ).fetchall()
    return _median_from_history([r["median"] for r in rows])


def _load_history_map(conn, table: str, id_col: str) -> dict:
    """Bulk-load history rows for the list endpoints in a single query.
    Returns {entity_id: [most recent median, next, ...]} sorted newest-first,
    excluding today's fresh rows and NULL medians. Truncated to _HISTORY_WINDOW
    per entity (Python side, since SQL LIMIT-per-group is awkward)."""
    today = date.today().isoformat()
    rows = conn.execute(
        f"SELECT {id_col} AS eid, median FROM {table} "
        f"WHERE median IS NOT NULL AND checked_at < ? "
        f"ORDER BY {id_col}, checked_at DESC",
        (today,),
    ).fetchall()
    out: dict = {}
    for r in rows:
        bucket = out.setdefault(r["eid"], [])
        if len(bucket) < _HISTORY_WINDOW:
            bucket.append(r["median"])
    return out


def _median_from_history(medians):
    """Shared logic: enough datapoints → statistics.median, else None."""
    if not medians or len(medians) < _MIN_HISTORY_POINTS:
        return None
    return statistics.median(medians)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/publishers")
def list_publishers():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT publisher, COUNT(*) AS n FROM comics "
            "GROUP BY publisher COLLATE NOCASE ORDER BY publisher COLLATE NOCASE"
        ).fetchall()
    return jsonify([{"publisher": r["publisher"], "count": r["n"]} for r in rows])


@app.route("/api/comics")
def list_comics():
    publisher = request.args.get("publisher", "").strip()
    q = request.args.get("q", "").strip()
    owned = request.args.get("owned", "").strip().lower()

    sql = "SELECT * FROM comics WHERE 1=1"
    params = []
    if publisher:
        sql += " AND publisher = ? COLLATE NOCASE"
        params.append(publisher)
    if owned in ("1", "true", "yes"):
        sql += " AND owned = 1"
    elif owned in ("0", "false", "no"):
        sql += " AND owned = 0"
    if q:
        sql += (
            " AND (title LIKE ? COLLATE NOCASE"
            " OR characters LIKE ? COLLATE NOCASE"
            " OR writer LIKE ? COLLATE NOCASE"
            " OR artist LIKE ? COLLATE NOCASE"
            " OR story_titles LIKE ? COLLATE NOCASE)"
        )
        like = f"%{q}%"
        params.extend([like, like, like, like, like])
    sql += " ORDER BY publisher COLLATE NOCASE, title COLLATE NOCASE, issue_number"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
        history_map = _load_history_map(conn, "comics_value_history", "comic_id")

    result = []
    for r in rows:
        d = dict(r)
        d["historical_median"] = _median_from_history(history_map.get(r["id"]))
        result.append(d)
    return jsonify(result)


@app.route("/api/comics/<int:comic_id>")
def get_comic(comic_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM comics WHERE id = ?", (comic_id,)).fetchone()
    if not row:
        abort(404)
    return jsonify(dict(row))


@app.route("/api/comics", methods=["POST"])
def create_comic():
    data = request.get_json(force=True)
    fields = [
        "publisher", "title", "issue_number", "cover_date", "on_sale_date",
        "price", "page_count", "cover_image", "writer", "artist",
        "cover_artist", "editor", "story_titles", "characters",
        "synopsis", "notes",
    ]
    values = [data.get(f) for f in fields]
    with get_db() as conn:
        cur = conn.execute(
            f"INSERT INTO comics ({', '.join(fields)}) "
            f"VALUES ({', '.join('?' * len(fields))})",
            values,
        )
        new_id = cur.lastrowid
    return jsonify({"id": new_id}), 201


@app.route("/api/comics/<int:comic_id>", methods=["PUT"])
def update_comic(comic_id):
    data = request.get_json(force=True)
    fields = [
        "publisher", "title", "issue_number", "cover_date", "on_sale_date",
        "price", "page_count", "cover_image", "writer", "artist",
        "cover_artist", "editor", "story_titles", "characters",
        "synopsis", "notes",
    ]
    sets = ", ".join(f"{f} = ?" for f in fields)
    values = [data.get(f) for f in fields] + [comic_id]
    with get_db() as conn:
        cur = conn.execute(f"UPDATE comics SET {sets} WHERE id = ?", values)
        if cur.rowcount == 0:
            abort(404)
    return jsonify({"ok": True})


@app.route("/api/comics/<int:comic_id>/owned", methods=["POST"])
def set_owned(comic_id):
    data = request.get_json(force=True, silent=True) or {}
    owned = 1 if data.get("owned") else 0
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE comics SET owned = ? WHERE id = ?", (owned, comic_id)
        )
        if cur.rowcount == 0:
            abort(404)
    return jsonify({"id": comic_id, "owned": bool(owned)})


@app.route("/api/stats")
def stats():
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, SUM(owned) AS owned FROM comics"
        ).fetchone()
    return jsonify({"total": row["total"], "owned": row["owned"] or 0})


@app.route("/api/comics/<int:comic_id>", methods=["DELETE"])
def delete_comic(comic_id):
    with get_db() as conn:
        cur = conn.execute("DELETE FROM comics WHERE id = ?", (comic_id,))
        if cur.rowcount == 0:
            abort(404)
    return jsonify({"ok": True})


ALLOWED_COVER_EXTS = {"jpg", "jpeg", "png", "gif", "webp"}


@app.route("/api/comics/<int:comic_id>/cover", methods=["POST"])
def upload_cover(comic_id):
    if "file" not in request.files:
        abort(400, "no file")
    f = request.files["file"]
    if not f.filename:
        abort(400, "empty filename")
    ext = f.filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_COVER_EXTS:
        abort(400, f"unsupported extension .{ext}")

    with get_db() as conn:
        exists = conn.execute("SELECT 1 FROM comics WHERE id = ?", (comic_id,)).fetchone()
        if not exists:
            abort(404)

        os.makedirs(COVERS_DIR, exist_ok=True)
        # Remove any prior file for this id (in case ext changed)
        for old_ext in ALLOWED_COVER_EXTS:
            old = os.path.join(COVERS_DIR, f"{comic_id}.{old_ext}")
            if os.path.exists(old):
                os.remove(old)

        filename = f"{comic_id}.{ext}"
        f.save(os.path.join(COVERS_DIR, filename))
        conn.execute("UPDATE comics SET cover_image = ? WHERE id = ?",
                     (filename, comic_id))
    return jsonify({"id": comic_id, "cover_image": filename})


@app.route("/api/comics/<int:comic_id>/cover", methods=["DELETE"])
def delete_cover(comic_id):
    with get_db() as conn:
        row = conn.execute("SELECT cover_image FROM comics WHERE id = ?",
                           (comic_id,)).fetchone()
        if not row:
            abort(404)
        if row["cover_image"]:
            path = os.path.join(COVERS_DIR, row["cover_image"])
            if os.path.exists(path):
                os.remove(path)
        conn.execute("UPDATE comics SET cover_image = NULL WHERE id = ?", (comic_id,))
    return jsonify({"id": comic_id, "cover_image": None})


_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


def _issue_year(row):
    """Pick the best year hint for an eBay query: on-sale > cover date > series year > 1967."""
    for field in ("on_sale_date", "cover_date"):
        val = row[field] if field in row.keys() else None
        if val:
            m = _YEAR_RE.search(val)
            if m:
                return int(m.group())
    if "series_year" in row.keys() and row["series_year"]:
        return int(row["series_year"])
    return 1967


@app.route("/api/comics/<int:comic_id>/ebay")
def search_ebay(comic_id):
    if _ebay_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, publisher, title, issue_number, on_sale_date, cover_date, series_year "
            "FROM comics WHERE id = ?",
            (comic_id,),
        ).fetchone()
        if not row:
            abort(404)
        year = _issue_year(row)
        try:
            listings = _ebay_client.search(
                publisher=row["publisher"],
                title=row["title"],
                issue_number=row["issue_number"] or "",
                year=year,
                limit=25,
            )
        except Exception as e:
            return jsonify({"error": str(e)}), 502
        # Reuse the same listings to persist the value fields — otherwise a
        # "Search eBay" click leaves the cached low/median stale and forces
        # the user to click the ↻ Refresh button (which would just hit eBay again).
        # Historical median is read BEFORE compute-and-store so today's fresh
        # row doesn't tilt the baseline it's about to be compared against.
        historical = _historical_median(conn, "comics_value_history", "comic_id", comic_id)
        value = _compute_and_store_value(conn, row, listings=listings)
    return jsonify({
        "query": f'{row["title"]} #{row["issue_number"]} {year} {row["publisher"]}',
        "listings": listings,
        "value": value if "error" not in value else None,
        "historical_median": historical,
    })


def _compute_and_store_value(conn, row, listings=None):
    """Compute low/median from top-5 listings and persist to the row.
    Fetches from eBay if listings not provided. Returns the new values dict,
    or an error dict."""
    if listings is None:
        year = _issue_year(row)
        try:
            listings = _ebay_client.search(
                publisher=row["publisher"],
                title=row["title"],
                issue_number=row["issue_number"] or "",
                year=year,
                limit=25,
            )
        except Exception as e:
            return {"error": str(e)}

    totals = sorted(l["total"] for l in listings if l.get("total") is not None)
    if not totals:
        conn.execute(
            "UPDATE comics SET value_low = NULL, value_median = NULL, "
            "value_count = 0, value_updated = ? WHERE id = ?",
            (date.today().isoformat(), row["id"]),
        )
        return {"low": None, "median": None, "count": 0,
                "updated": date.today().isoformat()}

    low = totals[0]
    median = statistics.median(totals[:5])
    updated = date.today().isoformat()
    conn.execute(
        "UPDATE comics SET value_low = ?, value_median = ?, "
        "value_count = ?, value_updated = ? WHERE id = ?",
        (low, median, len(totals), updated, row["id"]),
    )
    # Append to history so future searches have a baseline to compare against.
    conn.execute(
        "INSERT INTO comics_value_history (comic_id, checked_at, low, median, count) "
        "VALUES (?, ?, ?, ?, ?)",
        (row["id"], updated, low, median, len(totals)),
    )
    return {"low": low, "median": median, "count": len(totals),
            "updated": updated}


@app.route("/api/comics/<int:comic_id>/refresh-value", methods=["POST"])
def refresh_value(comic_id):
    if _ebay_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, publisher, title, issue_number, on_sale_date, "
            "cover_date, series_year FROM comics WHERE id = ?",
            (comic_id,),
        ).fetchone()
        if not row:
            abort(404)
        historical = _historical_median(conn, "comics_value_history", "comic_id", comic_id)
        result = _compute_and_store_value(conn, row)
    if "error" in result:
        return jsonify(result), 502
    return jsonify({"id": comic_id, **result, "historical_median": historical})


@app.route("/api/refresh-values", methods=["POST"])
def refresh_values_bulk():
    """Refresh value for owned comics by default, or all with ?scope=all."""
    if _ebay_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    scope = request.args.get("scope", "owned").lower()
    where = "" if scope == "all" else "WHERE owned = 1"

    updated = []
    errored = []
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT id, publisher, title, issue_number, on_sale_date, "
            f"cover_date, series_year FROM comics {where}"
        ).fetchall()
        for row in rows:
            r = _compute_and_store_value(conn, row)
            if "error" in r:
                errored.append({"id": row["id"], "error": r["error"]})
            else:
                updated.append({"id": row["id"], **r})
    return jsonify({
        "scope": scope,
        "processed": len(rows),
        "updated": len(updated),
        "errored": len(errored),
        "errors": errored[:5],
    })


# ---------------------------------------------------------------------------
# Coins
# ---------------------------------------------------------------------------

# Shared by the coin tabs and the printout so both list coins in the same order.
COIN_ORDER_BY = (
    "ORDER BY year, country COLLATE NOCASE, denomination COLLATE NOCASE, "
    "design COLLATE NOCASE, mint_mark, variety, id"
)


@app.route("/api/coins")
def list_coins():
    denomination = request.args.get("denomination", "").strip()
    variety = request.args.get("variety", "").strip()
    owned = request.args.get("owned", "").strip().lower()
    country = request.args.get("country", "").strip()
    collection = request.args.get("collection", "main").strip() or "main"

    sql = "SELECT * FROM coins WHERE collection = ?"
    params = [collection]
    if denomination:
        sql += " AND denomination = ? COLLATE NOCASE"
        params.append(denomination)
    if variety:
        sql += " AND variety = ? COLLATE NOCASE"
        params.append(variety)
    if country:
        sql += " AND country = ? COLLATE NOCASE"
        params.append(country)
    if owned in ("1", "true", "yes"):
        sql += " AND owned = 1"
    elif owned in ("0", "false", "no"):
        sql += " AND owned = 0"
    sql += " " + COIN_ORDER_BY

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
        history_map = _load_history_map(conn, "coins_value_history", "coin_id")

    result = []
    for r in rows:
        d = dict(r)
        d["historical_median"] = _median_from_history(history_map.get(r["id"]))
        result.append(d)
    return jsonify(result)


@app.route("/api/coins/denominations")
def coin_denominations():
    collection = request.args.get("collection", "main").strip() or "main"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT denomination, COUNT(*) AS n FROM coins "
            "WHERE collection = ? "
            "GROUP BY denomination ORDER BY MIN(id)",
            (collection,),
        ).fetchall()
    return jsonify([{"denomination": r["denomination"], "count": r["n"]} for r in rows])


@app.route("/api/coins/countries")
def coin_countries():
    """Distinct countries within a collection, most-common first."""
    collection = request.args.get("collection", "main").strip() or "main"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT country, COUNT(*) AS n FROM coins "
            "WHERE collection = ? "
            "GROUP BY country ORDER BY n DESC, country",
            (collection,),
        ).fetchall()
    return jsonify([{"country": r["country"], "count": r["n"]} for r in rows])


@app.route("/api/coins/stats")
def coin_stats():
    collection = request.args.get("collection", "main").strip() or "main"
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, SUM(owned) AS owned FROM coins "
            "WHERE collection = ?",
            (collection,),
        ).fetchone()
    return jsonify({"total": row["total"], "owned": row["owned"] or 0})


@app.route("/api/coins/<int:coin_id>/owned", methods=["POST"])
def set_coin_owned(coin_id):
    data = request.get_json(force=True, silent=True) or {}
    owned = 1 if data.get("owned") else 0
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE coins SET owned = ? WHERE id = ?", (owned, coin_id)
        )
        if cur.rowcount == 0:
            abort(404)
    return jsonify({"id": coin_id, "owned": bool(owned)})


@app.route("/api/coins/<int:coin_id>/grade", methods=["POST"])
def set_coin_grade(coin_id):
    """Record the slab grade string for the owned copy (e.g. 'MS66 RD Cameo').
    Blank/null clears the field, dropping the equal-or-better filter."""
    data = request.get_json(force=True, silent=True) or {}
    raw = data.get("owned_grade_str")
    grade_str = None
    if raw is not None:
        s = str(raw).strip()
        grade_str = s or None
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE coins SET owned_grade_str = ? WHERE id = ?",
            (grade_str, coin_id),
        )
        if cur.rowcount == 0:
            abort(404)
    return jsonify({"id": coin_id, "owned_grade_str": grade_str})


@app.route("/api/coins/<int:coin_id>/purchase", methods=["POST"])
def set_coin_purchase(coin_id):
    """Record what you paid for a coin. Empty/null values clear the field."""
    data = request.get_json(force=True, silent=True) or {}

    def _clean(val):
        if val is None:
            return None
        s = str(val).strip()
        return s or None

    raw_price = _clean(data.get("purchase_price"))
    try:
        price = float(raw_price) if raw_price is not None else None
    except (TypeError, ValueError):
        return jsonify({"error": "purchase_price must be a number"}), 400

    purchase_date = _clean(data.get("purchase_date"))
    purchase_notes = _clean(data.get("purchase_notes"))

    with get_db() as conn:
        cur = conn.execute(
            "UPDATE coins SET purchase_price = ?, purchase_date = ?, "
            "purchase_notes = ? WHERE id = ?",
            (price, purchase_date, purchase_notes, coin_id),
        )
        if cur.rowcount == 0:
            abort(404)
    return jsonify({
        "id": coin_id,
        "purchase_price": price,
        "purchase_date": purchase_date,
        "purchase_notes": purchase_notes,
    })


@app.route("/api/coins/<int:coin_id>/image", methods=["POST"])
def upload_coin_image(coin_id):
    if "file" not in request.files:
        abort(400, "no file")
    f = request.files["file"]
    if not f.filename:
        abort(400, "empty filename")
    ext = f.filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_COVER_EXTS:
        abort(400, f"unsupported extension .{ext}")

    with get_db() as conn:
        exists = conn.execute("SELECT 1 FROM coins WHERE id = ?", (coin_id,)).fetchone()
        if not exists:
            abort(404)

        os.makedirs(COIN_IMAGES_DIR, exist_ok=True)
        for old_ext in ALLOWED_COVER_EXTS:
            old = os.path.join(COIN_IMAGES_DIR, f"{coin_id}.{old_ext}")
            if os.path.exists(old):
                os.remove(old)

        filename = f"{coin_id}.{ext}"
        f.save(os.path.join(COIN_IMAGES_DIR, filename))
        conn.execute("UPDATE coins SET image = ? WHERE id = ?", (filename, coin_id))
    return jsonify({"id": coin_id, "image": filename})


@app.route("/api/coins/<int:coin_id>/image", methods=["DELETE"])
def delete_coin_image(coin_id):
    with get_db() as conn:
        row = conn.execute("SELECT image FROM coins WHERE id = ?", (coin_id,)).fetchone()
        if not row:
            abort(404)
        if row["image"]:
            path = os.path.join(COIN_IMAGES_DIR, row["image"])
            if os.path.exists(path):
                os.remove(path)
        conn.execute("UPDATE coins SET image = NULL WHERE id = ?", (coin_id,))
    return jsonify({"id": coin_id, "image": None})


def _coin_ebay_query(row):
    """Human-readable search string shown in the modal header.

    If the coin has an ebay_query override set, it wins verbatim — the
    auto-generated query is a decent default for common single coins but
    doesn't handle multi-coin sets, foreign commemoratives, or anything
    whose formal description doesn't match how sellers write their titles.
    """
    if "ebay_query" in row.keys() and row["ebay_query"]:
        return row["ebay_query"]
    country = (row["country"] if "country" in row.keys() else "US") or "US"
    prefix = "" if country == "US" else f"{country} "
    v = (row["variety"] or "").lower()
    variety_hint = ""
    if v == "sms":
        variety_hint = "SMS "
    elif v == "prooflike":
        variety_hint = "Prooflike "
    elif v == "specimen":
        variety_hint = "Specimen "
    return f"{prefix}{row['year']} {variety_hint}{row['design']} {row['denomination']}"


@app.route("/api/coins/<int:coin_id>/ebay")
def coin_ebay(coin_id):
    if _ebay_coin_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, denomination, design, year, variety, owned, owned_grade_str, country, ebay_query "
            "FROM coins WHERE id = ?",
            (coin_id,),
        ).fetchone()
        if not row:
            abort(404)
        try:
            listings = _ebay_coin_client.search(
                denomination=row["denomination"],
                design=row["design"],
                year=row["year"],
                variety=row["variety"],
                limit=25,
                owned_grade_str=row["owned_grade_str"] if row["owned"] else None,
                country=row["country"] if "country" in row.keys() else None,
                raw_query=row["ebay_query"] if "ebay_query" in row.keys() else None,
            )
        except Exception as e:
            return jsonify({"error": str(e)}), 502
        # Reuse the listings to persist the value fields — same fix as the comics
        # /ebay route: one search does both display and cache update.
        historical = _historical_median(conn, "coins_value_history", "coin_id", coin_id)
        value = _compute_and_store_coin_value(conn, row, listings=listings)
    return jsonify({
        "query": _coin_ebay_query(row),
        "listings": listings,
        "value": value if "error" not in value else None,
        "historical_median": historical,
    })


def _compute_and_store_coin_value(conn, row, listings=None):
    if listings is None:
        try:
            listings = _ebay_coin_client.search(
                denomination=row["denomination"],
                design=row["design"],
                year=row["year"],
                variety=row["variety"],
                limit=25,
                owned_grade_str=(
                    row["owned_grade_str"]
                    if ("owned_grade_str" in row.keys() and row["owned"])
                    else None
                ),
                country=row["country"] if "country" in row.keys() else None,
                raw_query=(
                    row["ebay_query"] if "ebay_query" in row.keys() else None
                ),
            )
        except Exception as e:
            return {"error": str(e)}

    totals = sorted(l["total"] for l in listings if l.get("total") is not None)
    updated = date.today().isoformat()
    if not totals:
        conn.execute(
            "UPDATE coins SET value_low = NULL, value_median = NULL, "
            "value_count = 0, value_updated = ? WHERE id = ?",
            (updated, row["id"]),
        )
        return {"low": None, "median": None, "count": 0, "updated": updated}

    low = totals[0]
    median = statistics.median(totals[:5])
    conn.execute(
        "UPDATE coins SET value_low = ?, value_median = ?, "
        "value_count = ?, value_updated = ? WHERE id = ?",
        (low, median, len(totals), updated, row["id"]),
    )
    conn.execute(
        "INSERT INTO coins_value_history (coin_id, checked_at, low, median, count) "
        "VALUES (?, ?, ?, ?, ?)",
        (row["id"], updated, low, median, len(totals)),
    )
    return {"low": low, "median": median, "count": len(totals), "updated": updated}


@app.route("/api/coins/<int:coin_id>/refresh-value", methods=["POST"])
def refresh_coin_value(coin_id):
    if _ebay_coin_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, denomination, design, year, variety, owned, owned_grade_str, country, ebay_query "
            "FROM coins WHERE id = ?",
            (coin_id,),
        ).fetchone()
        if not row:
            abort(404)
        historical = _historical_median(conn, "coins_value_history", "coin_id", coin_id)
        result = _compute_and_store_coin_value(conn, row)
    if "error" in result:
        return jsonify(result), 502
    return jsonify({"id": coin_id, **result, "historical_median": historical})


@app.route("/api/coins/refresh-values", methods=["POST"])
def refresh_coin_values_bulk():
    if _ebay_coin_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    scope = request.args.get("scope", "owned").lower()
    where = "" if scope == "all" else "WHERE owned = 1"

    updated = []
    errored = []
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT id, denomination, design, year, variety, owned, owned_grade_str, country, ebay_query "
            f"FROM coins {where}"
        ).fetchall()
        for row in rows:
            r = _compute_and_store_coin_value(conn, row)
            if "error" in r:
                errored.append({"id": row["id"], "error": r["error"]})
            else:
                updated.append({"id": row["id"], **r})
    return jsonify({
        "scope": scope,
        "processed": len(rows),
        "updated": len(updated),
        "errored": len(errored),
        "errors": errored[:5],
    })


COLLECTION_TITLES = {
    "main":    "1967 Coin Set",
    "miranda": "Miranda's Coins",
    "maia":    "Maia's Coins",
}


@app.route("/coins/print")
def print_coin_list():
    """Printable one-page summary of a coin collection — description, paid,
    eBay completed value, and a live value only where there is no completed
    one. Sorted by year, country, then coin. Opens in a new tab; user
    triggers Ctrl+P from there. `@media print` hides the header controls."""
    collection = request.args.get("collection", "main").strip() or "main"
    title = COLLECTION_TITLES.get(collection, collection)

    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, year, mint_mark, denomination, design, country, variety, composition, "
            "       purchase_price, owned, owned_grade_str, "
            "       value_low, value_median, value_updated, sold_low, sold_high "
            "FROM coins WHERE collection = ? "
            + COIN_ORDER_BY,
            (collection,),
        ).fetchall()

    def sold(r):
        """(low, high) from completed listings. Entered by hand only; the eBay
        refresh never touches these."""
        if r["sold_low"] is not None and r["sold_high"] is not None:
            return r["sold_low"], r["sold_high"]
        return None

    def live(r):
        """(low, typical) asking prices, only when there's no completed value."""
        if sold(r) is None and r["value_median"] is not None:
            return r["value_low"], r["value_median"]
        return None

    def describe(r):
        mm = f"-{r['mint_mark']}" if r["mint_mark"] else ""
        country = r["country"] or ""
        denom = r["denomination"] or ""
        design = r["design"] or ""
        slab = f" [Slabbed: {r['owned_grade_str']}]" if r["owned_grade_str"] else ""
        # Proofs are worth more than regular strikes, and silver proofs more
        # than clad ones. Skipped where the design text already says "proof".
        proof = ""
        if r["variety"] == "Proof" and "proof" not in design.lower():
            silver = (r["composition"] or "").lower().startswith(("silver", "sterling"))
            proof = " (Silver Proof)" if silver else " (Proof)"
        return f"{r['year']}{mm} {country} {denom} — {design}{proof}{slab}".strip()

    total_paid = sum((r["purchase_price"] or 0) for r in rows)
    counted = sum(1 for r in rows if r["purchase_price"] is not None)
    # Value totals cover owned coins only: midpoint of the completed range,
    # or the typical live price where there's no completed value.
    sold_values = [sum(sold(r)) / 2 for r in rows if r["owned"] and sold(r)]
    live_values = [live(r)[1] for r in rows if r["owned"] and live(r)]
    checked = sorted(r["value_updated"] for r in rows if live(r) and r["value_updated"])

    items = [
        {
            "description": describe(r),
            "paid": r["purchase_price"],
            "sold": sold(r),
            "live": live(r),
        }
        for r in rows
    ]

    return render_template(
        "coin_print.html",
        title=title,
        items=items,
        total_paid=total_paid,
        counted=counted,
        total_rows=len(rows),
        total_sold=sum(sold_values),
        count_sold=len(sold_values),
        total_live=sum(live_values),
        count_live=len(live_values),
        any_sold=any(it["sold"] for it in items),
        checked_from=checked[0] if checked else None,
        checked_to=checked[-1] if checked else None,
    )


@app.route("/coin-images/<path:filename>")
def coin_image(filename):
    return send_from_directory(COIN_IMAGES_DIR, filename)


@app.route("/covers/<path:filename>")
def cover(filename):
    return send_from_directory(COVERS_DIR, filename)


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5057, debug=True)
