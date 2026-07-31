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
        """)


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
    return jsonify([dict(r) for r in rows])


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
            "SELECT publisher, title, issue_number, on_sale_date, cover_date, series_year "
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
    return jsonify({
        "query": f'{row["title"]} #{row["issue_number"]} {year} {row["publisher"]}',
        "listings": listings,
    })


def _compute_and_store_value(conn, row):
    """Search eBay for this comic, compute low/median from top-5 filtered
    listings, persist to the row. Returns a dict with the new values,
    or an error dict."""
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
        result = _compute_and_store_value(conn, row)
    if "error" in result:
        return jsonify(result), 502
    return jsonify({"id": comic_id, **result})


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

@app.route("/api/coins")
def list_coins():
    denomination = request.args.get("denomination", "").strip()
    variety = request.args.get("variety", "").strip()
    owned = request.args.get("owned", "").strip().lower()

    sql = "SELECT * FROM coins WHERE 1=1"
    params = []
    if denomination:
        sql += " AND denomination = ? COLLATE NOCASE"
        params.append(denomination)
    if variety:
        sql += " AND variety = ? COLLATE NOCASE"
        params.append(variety)
    if owned in ("1", "true", "yes"):
        sql += " AND owned = 1"
    elif owned in ("0", "false", "no"):
        sql += " AND owned = 0"
    sql += " ORDER BY id"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/coins/denominations")
def coin_denominations():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT denomination, COUNT(*) AS n FROM coins "
            "GROUP BY denomination ORDER BY MIN(id)"
        ).fetchall()
    return jsonify([{"denomination": r["denomination"], "count": r["n"]} for r in rows])


@app.route("/api/coins/stats")
def coin_stats():
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, SUM(owned) AS owned FROM coins"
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
    is_sms = (row["variety"] or "").lower() == "sms"
    if is_sms:
        return f"{row['year']} SMS {row['design']} {row['denomination']}"
    return f"{row['year']} {row['design']} {row['denomination']}"


@app.route("/api/coins/<int:coin_id>/ebay")
def coin_ebay(coin_id):
    if _ebay_coin_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT denomination, design, year, variety FROM coins WHERE id = ?",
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
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    return jsonify({"query": _coin_ebay_query(row), "listings": listings})


def _compute_and_store_coin_value(conn, row):
    try:
        listings = _ebay_coin_client.search(
            denomination=row["denomination"],
            design=row["design"],
            year=row["year"],
            variety=row["variety"],
            limit=25,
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
    return {"low": low, "median": median, "count": len(totals), "updated": updated}


@app.route("/api/coins/<int:coin_id>/refresh-value", methods=["POST"])
def refresh_coin_value(coin_id):
    if _ebay_coin_client is None:
        return jsonify({"error": "eBay credentials not configured"}), 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, denomination, design, year, variety FROM coins WHERE id = ?",
            (coin_id,),
        ).fetchone()
        if not row:
            abort(404)
        result = _compute_and_store_coin_value(conn, row)
    if "error" in result:
        return jsonify(result), 502
    return jsonify({"id": coin_id, **result})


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
            f"SELECT id, denomination, design, year, variety FROM coins {where}"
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


@app.route("/coin-images/<path:filename>")
def coin_image(filename):
    return send_from_directory(COIN_IMAGES_DIR, filename)


@app.route("/covers/<path:filename>")
def cover(filename):
    return send_from_directory(COVERS_DIR, filename)


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5057, debug=True)
