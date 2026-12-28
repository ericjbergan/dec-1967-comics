"""
Lightweight eBay Browse API client for searching Silver Age comics.

Simpler than the book-catalog version — no format-detection filtering,
no ChatGPT edition matching, no price-estimate logic. Just: give me the
Buy It Now + auction listings that match "Amazing Spider-Man #55" so I
can eyeball prices and click through.
"""
import base64
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Tuple

import requests

# eBay category: 63 = "Comic Books" under Collectibles > Comics.
# We keep it wide so cross-listed and category-tagged items still surface.
COMIC_CATEGORY_IDS = "63"

# ZIP used to force calculated-shipping quotes. NYC keeps costs middle-of-the-road
# for a US buyer; the actual buyer's ZIP would give a slightly different number.
DEFAULT_SHIPPING_ZIP = "10001"


class eBayComicSearch:
    PROD_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
    PROD_BROWSE_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
    PROD_ITEM_URL = "https://api.ebay.com/buy/browse/v1/item/"
    SANDBOX_TOKEN_URL = "https://api.sandbox.ebay.com/identity/v1/oauth2/token"
    SANDBOX_BROWSE_URL = "https://api.sandbox.ebay.com/buy/browse/v1/item_summary/search"
    SANDBOX_ITEM_URL = "https://api.sandbox.ebay.com/buy/browse/v1/item/"

    def __init__(self, app_id: str, cert_id: str, sandbox: bool = False):
        self.app_id = app_id
        self.cert_id = cert_id
        self.sandbox = sandbox
        self.token_url = self.SANDBOX_TOKEN_URL if sandbox else self.PROD_TOKEN_URL
        self.browse_url = self.SANDBOX_BROWSE_URL if sandbox else self.PROD_BROWSE_URL
        self.item_url = self.SANDBOX_ITEM_URL if sandbox else self.PROD_ITEM_URL
        self._token: Optional[str] = None
        self._token_expires: Optional[datetime] = None

    def _get_token(self) -> str:
        if self._token and self._token_expires and datetime.now() < self._token_expires:
            return self._token

        creds = base64.b64encode(f"{self.app_id}:{self.cert_id}".encode()).decode()
        resp = requests.post(
            self.token_url,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": f"Basic {creds}",
            },
            data={
                "grant_type": "client_credentials",
                "scope": "https://api.ebay.com/oauth/api_scope",
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        expires_in = int(data.get("expires_in", 7200))
        self._token_expires = datetime.now() + timedelta(seconds=expires_in - 200)
        return self._token

    def search(
        self,
        publisher: str,
        title: str,
        issue_number: str,
        year: int = 1967,
        limit: int = 25,
    ) -> List[Dict]:
        """
        Query eBay for a specific comic issue and return simplified listings.

        Query format: '{title} #{issue} {year} {publisher}'. The year is
        essential for Silver Age books — without it, modern reprints of
        the same issue number drown out the original.
        """
        token = self._get_token()

        # Strip leading "The " from titles to widen matches
        display_title = title
        if title.lower().startswith("the "):
            display_title = title[4:]

        # Quote the title so eBay treats it as a phrase, not loose words.
        # For a common phrase like "Secret Wars", unquoted searches surface
        # every tie-in ("Secret Wars 2099", "Secret Wars: Battleworld", …).
        query = f'"{display_title}" #{issue_number} {year} {publisher}'.strip()

        resp = requests.get(
            self.browse_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            },
            params={
                "q": query,
                "limit": 200,  # fetch max so post-filter has room
                "category_ids": COMIC_CATEGORY_IDS,
                "filter": "deliveryCountry:US",
                # No sort — use eBay's bestMatch relevance so tie-in cheap
                # junk doesn't drown out real main-series listings. We sort
                # by price client-side after our strict-title filter runs.
            },
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()

        # Build a regex requiring the listing title to START with "{title}"
        # (optionally after a bland brand/date prefix), then optional year in
        # parens, then "#{issue}". This anchors the match at the start so
        # tie-in prefixes like "CIVIL WAR:", "Battleworld Runaways - ",
        # or "Marvel: X-Tinction Agenda - " get rejected — they push our
        # title into the middle of the listing name.
        title_pat = re.escape(display_title)
        issue_pat = re.escape(issue_number) if issue_number else r"\d+"
        prefix_pat = (
            r"(?:"
            r"marvel(?:\s+comics)?\s+|"
            r"dc(?:\s+comics)?\s+|"
            r"\d{4}\s+(?:marvel|dc)(?:\s+comics)?\s+|"
            r"the\s+"
            r")?"
        )
        strict_re = re.compile(
            rf"^\s*{prefix_pat}{title_pat}\s+(?:\(\d{{4}}\)\s+)?#\s*{issue_pat}\b",
            re.IGNORECASE,
        )
        # Drop retailer-incentive and variant-cover listings — they skew price
        # heavily and rarely match what a normal collector has on the shelf.
        variant_re = re.compile(
            r"\b(?:variant|incentive|sketch\s+variant|blank\s+sketch|"
            r"virgin\s+cover|foil|1:\d+|custom\s+edition|action\s+figure)\b",
            re.IGNORECASE,
        )
        # Drop professionally graded/slabbed copies — they carry a big
        # premium unrelated to raw condition.
        graded_re = re.compile(
            r"\b(?:cgc|cbcs|pgx|egs|graded|slabbed|slab)\b",
            re.IGNORECASE,
        )
        # Drop titles that flag known low/damaged condition. Includes
        # explicit descriptors ("coverless", "missing cover"), incomplete-
        # book markers ("water damage", "torn", "reader copy"), and raw
        # grade shorthand at the low end (Fair through Very Good-minus,
        # i.e. numeric grades <= 4.5 or the letters Fair/Poor/GD/GD+).
        poor_re = re.compile(
            r"\b(?:"
            r"missing\s+cover|no\s+cover|coverless|"
            r"missing\s+pages?|incomplete|"
            r"water\s+damage[d]?|water[- ]?stain[ed]*|"
            r"torn|tape|taped|repaired|restored|"
            r"reader\s+copy|reading\s+copy|"
            r"poor(?:\s+condition)?|fair(?:\s+condition)?|"
            r"low\s+grade|"
            r"pr\s*0\.5|fr\s*1\.0|gd\s*1\.5|gd\+?\s*2\.0|"
            r"vg-\s*3\.5|vg\s*4\.0|vg\+?\s*4\.5|"
            r"(?:^|[^\d.])[0-4]\.[05]\s*(?:$|[^\d])"
            r")\b",
            re.IGNORECASE,
        )

        results = []
        for item in data.get("itemSummaries", []):
            listing_title = item.get("title", "")
            if not strict_re.search(listing_title):
                continue
            if variant_re.search(listing_title):
                continue
            if graded_re.search(listing_title):
                continue
            if poor_re.search(listing_title):
                continue
            if len(results) >= limit:
                break
            price = item.get("price") or {}
            image = item.get("image") or {}
            thumbnails = item.get("thumbnailImages") or []
            thumb_url = image.get("imageUrl")
            if not thumb_url and thumbnails:
                thumb_url = thumbnails[0].get("imageUrl")

            buying_options = item.get("buyingOptions") or []

            price_val = _to_float(price.get("value"))
            shipping_val, shipping_free = _extract_shipping(item)
            total_val = None
            if price_val is not None and shipping_val is not None:
                total_val = price_val + shipping_val

            results.append({
                "item_id": item.get("itemId"),
                "title": item.get("title", ""),
                "price": price_val,
                "shipping": shipping_val,
                "shipping_free": shipping_free,
                "total": total_val,
                "currency": price.get("currency", "USD"),
                "condition": item.get("condition") or "Unknown",
                "buying_options": buying_options,
                "url": item.get("itemWebUrl", ""),
                "thumbnail": thumb_url,
                "seller": (item.get("seller") or {}).get("username", ""),
            })

        self._fill_missing_shipping(results)
        # Sort by total price ascending (nulls last) so cheapest bubble up
        results.sort(key=lambda r: (r.get("total") is None, r.get("total") or 0))
        return results

    def _fill_missing_shipping(self, results: List[Dict]) -> None:
        """Fetch item details in parallel for any listing whose summary
        didn't include a shipping amount (calculated-shipping listings)."""
        needs = [r for r in results if r["shipping"] is None and r.get("item_id")]
        if not needs:
            return

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {
                pool.submit(self._fetch_item_shipping, r["item_id"]): r
                for r in needs
            }
            for future in futures:
                shipping, free = future.result()
                r = futures[future]
                if shipping is None:
                    continue
                r["shipping"] = shipping
                r["shipping_free"] = free
                if r["price"] is not None:
                    r["total"] = r["price"] + shipping

    def _fetch_item_shipping(self, item_id: str) -> Tuple[Optional[float], bool]:
        """Fetch full item details to resolve calculated shipping for a US ZIP."""
        try:
            token = self._get_token()
            resp = requests.get(
                f"{self.item_url}{item_id}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
                    "X-EBAY-C-ENDUSERCTX":
                        f"contextualLocation=country=US,zip={DEFAULT_SHIPPING_ZIP}",
                },
                timeout=8,
            )
            resp.raise_for_status()
            return _extract_shipping(resp.json())
        except requests.RequestException:
            return (None, False)


class eBayCoinSearch(eBayComicSearch):
    """
    Coin-specific eBay search. Reuses the OAuth + shipping infrastructure
    from the comic-search class but has its own query format, category,
    and filter regexes.

    Filters listings to *top-tier graded* singles — PCGS or NGC only —
    matching the year, denomination, design, and variety (Business Strike
    vs SMS). ANACS, ICG, and generic "graded/slab" listings are excluded:
    they command 15–30% less at auction, so mixing them would understate
    the medians for a PCGS/NGC-quality collection. Rejects "details" grades,
    damaged coins, and roll/lot listings.
    """

    # eBay leaf categories. 253 = Coins: US; 3410 = Coins: Canada.
    COIN_CATEGORY_US = "253"
    COIN_CATEGORY_CANADA = "3410"

    # Require the top-two grading services by name. Numeric grades alone
    # (MS65, PF67, etc.) aren't sufficient — a raw-coin seller can type
    # "MS65" for any coin, and lower-tier services also use those grades.
    _GRADED_RE = re.compile(r"\b(?:pcgs|ngc)\b", re.IGNORECASE)
    _DAMAGED_RE = re.compile(
        r"\b(?:cleaned|polished|corroded|corrosion|environmental\s+damage|"
        r"holed|damaged|scratched|bent|dent(?:ed)?|"
        r"problem\s+coin|details?\s+grade|genuine\s+coin|"
        r"cull|worn|junk)\b",
        re.IGNORECASE,
    )
    _MULTI_RE = re.compile(
        r"\b(?:roll|lot\s+of|bulk|wholesale|hoard|\d+\s+coins?\b|"
        r"\d+\s*pcs?\b|mixed\s+lot)\b",
        re.IGNORECASE,
    )
    # Reject paper-money listings when the coin/note share a denomination
    # (Italy 500 Lire, Netherlands 25 Cent, USSR 1 Ruble all have banknote
    # counterparts that would otherwise flood a coin search). "P#146b" and
    # "Pick 146" style catalog refs are the giveaway on foreign notes.
    _BANKNOTE_RE = re.compile(
        r"(?:\b(?:banknote|bank\s*note|paper\s*money|pick|billet)\b"
        r"|\bp[#\-\s]?\d+[a-z]?\b"
        # Fayette catalog for French banknotes: F.61, Fay-61a, Fayette:61.5, etc.
        r"|\b(?:fayette|fay|f)\s*[#\-.:\s]\s*\d+[a-z]?\b"
        # Specific print date on the note: 1967-05-05, 5-5-1967, 5.5.67 etc.
        # (coins never carry a day-precision date)
        r"|\b\d{4}[-./]\d{1,2}[-./]\d{1,2}\b"
        r"|\b\d{1,2}[-./]\d{1,2}[-./]\d{2,4}\b)",
        re.IGNORECASE,
    )
    # Country synonyms accepted as a "the listing is about this country"
    # marker in world mode. Deliberately excludes language adjectives
    # ("french", "german", "italian", "dutch", "english") — those turn up in
    # unrelated listings that describe the LANGUAGE on the coin, not its
    # country of issue (e.g. Belgian coins with "French text" leaking into
    # France results).
    _COUNTRY_SYNONYMS = {
        "ireland": ["ireland", "irish", "eire", "éire"],
        "france": ["france", "francaise", "française", "républicaine", "republique francaise"],
        "italy": ["italy", "italia", "italiana", "repubblica italiana"],
        "germany": ["germany", "deutsche", "deutschland", "brd", "ddr"],
        "netherlands": ["netherlands", "nederland", "holland", "juliana"],
        "switzerland": ["switzerland", "swiss", "helvetia", "schweiz", "suisse", "confoederatio"],
        "japan": ["japan", "japanese", "nippon", "showa"],
        "vatican": ["vatican", "vaticano", "citta del vaticano", "paul vi"],
        "israel": ["israel", "israeli"],
        "south africa": ["south africa", "suid afrika", "suid-afrika", "krugerrand"],
        "mexico": ["mexico", "mexicano", "mexicana", "estados unidos mexicanos"],
        "uk": ["uk", "britain", "british", "england", "great britain"],
        "new zealand": ["new zealand", "nz"],
        "australia": ["australia", "australian", "aussie"],
        "ussr": ["ussr", "soviet", "cccp", "russia", "russian"],
    }
    # Cross-country denomination conflicts. If country=X and any of these
    # tokens appear in the listing title, treat it as a different country's
    # coin and reject. Most useful for franc / lira / mark countries that
    # share denomination names with sibling issuers.
    _COUNTRY_EXCLUDES = {
        "italy": ["vatican", "vaticano", "san marino", "somalia"],
        "vatican": ["san marino", "somalia"],
        "france": ["belgium", "belgique", "belgian", "luxembourg", "swiss", "switzerland"],
        "switzerland": ["france", "belgium", "belgique"],
    }

    _SMS_HINT_RE = re.compile(
        r"\b(?:sms|special\s+mint\s+set)\b",
        re.IGNORECASE,
    )

    # Grade prefix + number, e.g. "MS66", "SP 67", "PR68", "PL66". Prefixes
    # are different strike categories and must never be freely mixed (PL is
    # Prooflike — a Canadian variant with mirror-like fields, distinct from
    # both regular MS and true PR/PF).
    _GRADE_RE = re.compile(r"\b(MS|SP|PR|PF|PL)\s*(\d{2})\b", re.IGNORECASE)
    # Copper color designation on the slab label.
    _COLOR_RE = re.compile(r"\b(RD|RB|BN)\b", re.IGNORECASE)
    # Cameo tier — Deep/Ultra collapses to "DCAM"; plain Cameo to "CAM".
    _CAMEO_DEEP_RE = re.compile(r"\b(?:deep\s+cameo|ultra\s+cameo|dcam|ucam)\b", re.IGNORECASE)
    _CAMEO_RE = re.compile(r"\bcam(?:eo)?\b", re.IGNORECASE)

    @classmethod
    def parse_grade_spec(cls, text: str) -> Optional[Dict]:
        """Parse a slab grade string ('MS66 RD Cameo', 'SP 67 DCAM', 'MS66')
        into a dict with keys prefix / number / color / cameo. Missing keys
        act as wildcards during filtering. Returns None if unparseable."""
        if not text:
            return None
        m = cls._GRADE_RE.search(text)
        if not m:
            return None
        spec: Dict = {"prefix": m.group(1).upper(), "number": int(m.group(2))}
        color_m = cls._COLOR_RE.search(text)
        if color_m:
            spec["color"] = color_m.group(1).upper()
        # Deep/Ultra first so 'cameo' doesn't shadow it.
        if cls._CAMEO_DEEP_RE.search(text):
            spec["cameo"] = "DCAM"
        elif cls._CAMEO_RE.search(text):
            spec["cameo"] = "CAM"
        else:
            spec["cameo"] = None  # explicit "no cameo" — mustn't match Cameo listings
        return spec

    # Grading services label the same underlying strike category differently:
    # NGC uses MS for 1965–67 SMS coins, PCGS uses SP for those same coins.
    # NGC uses PF for proofs, PCGS uses PR. Treat each pair as equivalent so
    # the filter doesn't reject a legitimate comp from the other service.
    _PREFIX_EQUIVALENCE = {"MS": "MS_SP", "SP": "MS_SP", "PR": "PR_PF", "PF": "PR_PF"}

    @classmethod
    def _prefix_family(cls, prefix: str) -> str:
        return cls._PREFIX_EQUIVALENCE.get(prefix, prefix)

    @staticmethod
    def _phrase_in_title(phrase: str, lower_title: str) -> bool:
        """Loose keyword match: use the last non-digit word of `phrase`,
        strip a trailing 's', and check for it as a substring of the
        already-lowercased listing title. Handles 'Cent'/'Cents',
        'Dollar'/'Dollars', 'Flying Goose' → 'goose', etc."""
        words = [w for w in phrase.lower().split() if not w.isdigit()]
        if not words:
            return True
        stem = words[-1].rstrip("s")
        return bool(stem) and stem in lower_title

    # Pre-decimal and other world denominations where a plain last-word match
    # collides across siblings ("3 Pence" and "6 Pence" both contain "pence").
    # Map the raw denomination string to the substrings that would legitimately
    # appear in an eBay title for that specific coin.
    _WORLD_DENOM_SYNONYMS = {
        "1/2 penny": ["1/2 penny", "half penny", "halfpenny", "1/2d"],
        "1 penny": ["1 penny", "one penny", "1d "],
        "3 pence": ["3 pence", "threepence", "three pence", "3d "],
        "6 pence": ["6 pence", "sixpence", "six pence", "6d "],
        "1 shilling": ["1 shilling", "one shilling", "1/-", "1s "],
        "2 shillings": ["2 shillings", "two shillings", "florin", "2/-"],
        "half crown": ["half crown", "halfcrown", "half-crown", "2/6"],
    }

    @classmethod
    def _world_denom_in_title(cls, denom: str, lower_title: str) -> bool:
        """Stricter denomination gate for non-US/Canada coins.

        Requires the specific denomination (e.g. '3 pence') to appear rather
        than just the trailing word ('pence'), so the '3 Pence' row doesn't
        eat every 6 Pence listing. Falls back to the digits-preserved form
        of the denomination for anything not in the synonym table."""
        d = (denom or "").lower().strip()
        if not d:
            return True
        needles = cls._WORLD_DENOM_SYNONYMS.get(d)
        if needles is None:
            # Default: require the raw denomination string as a substring.
            # This keeps '10 Rappen', '500 Lire', '10 Lirot', 'Krugerrand',
            # 'Half Crown' etc. working with a single check.
            needles = [d]
        return any(n in lower_title for n in needles)

    @classmethod
    def _listing_matches_spec(cls, title: str, spec: Dict) -> bool:
        """Return True if the listing is 'equal or better' than the owner's spec.

        Grade is >= (a better example is a valid comp for the owner's tier),
        but color / cameo tier / strike-prefix family must MATCH the owner's
        exactly, otherwise the median gets polluted by different-SKU listings
        that trade at very different prices.
        """
        listing = cls.parse_grade_spec(title)
        if not listing:
            return False
        if cls._prefix_family(listing["prefix"]) != cls._prefix_family(spec["prefix"]):
            return False
        if listing["number"] < spec["number"]:
            return False
        # Color match if the owner specified one (silver/nickel/etc. have none).
        if spec.get("color") and listing.get("color") != spec["color"]:
            return False
        # Cameo tier: exact match on both sides (including "none" on one, cameo
        # on the other → mismatch).
        if spec.get("cameo") != listing.get("cameo"):
            return False
        return True

    def search(
        self,
        denomination: str,
        design: str,
        year: int,
        variety: str,
        limit: int = 25,
        owned_grade_str: Optional[str] = None,
        country: Optional[str] = None,
        raw_query: Optional[str] = None,
    ) -> List[Dict]:
        """When `raw_query` is set, use it verbatim and skip the strict
        title filters (denomination/design/graded/multi-coin) — that path
        is for oddball items (multi-coin sets, foreign commemoratives) where
        the auto-derived filters would reject legitimate matches. The year
        check and damaged-lot rejection still apply."""
        token = self._get_token()

        v = (variety or "").lower()
        is_sms = v == "sms"
        # Variety hint biases eBay's ranker toward the right collector product
        # (SMS / Prooflike / Specimen sell alongside business strikes, and the
        # only-graded post-filter can't distinguish them without help).
        variety_hint = ""
        if v == "sms":
            variety_hint = "SMS "
        elif v == "prooflike":
            variety_hint = "Prooflike PL "
        elif v == "specimen":
            variety_hint = "Specimen SP "
        # For non-US coins, prepend the country so eBay's search returns
        # the right coinage — otherwise "1967 Rock Dove Cent" collides
        # heavily with unrelated listings and misses the Canadian centennial.
        country_prefix = ""
        cl = (country or "").lower()
        if country and cl not in ("us", "usa", "united states"):
            country_prefix = f"{country} "
        # "World mode" covers everything outside US/Canada, where the coinage
        # is overwhelmingly raw (not slabbed) and eBay titles rarely include
        # the design name — a typical Irish 3d listing reads "IRELAND 3 PENCE
        # 1967" with no "Hare" and no PCGS/NGC. Requiring either would filter
        # every legit hit out. World mode uses a simpler query and skips the
        # design/graded/SMS post-filters.
        is_world = bool(country) and cl not in ("us", "usa", "united states", "canada")
        if raw_query:
            query = raw_query
        elif is_world:
            query = f"{country_prefix}{year} {denomination}"
        else:
            # Include "PCGS NGC" to bias eBay's own scoring toward graded
            # listings; the regex filter below still admits any of the major
            # grading services or numeric grades in the title.
            query = f"{country_prefix}{year} {variety_hint}{design} {denomination} PCGS NGC"

        # Choose the right category leaf so listings actually appear.
        # US coins live under 253; Canadian coins under 3410. Anything else,
        # skip the category filter and rely on the query text + post-filters.
        if country and country.lower() == "canada":
            category_id = self.COIN_CATEGORY_CANADA
        elif not country or country.lower() in ("us", "usa", "united states"):
            category_id = self.COIN_CATEGORY_US
        else:
            category_id = None

        params = {
            "q": query,
            "limit": 200,
            "filter": "deliveryCountry:US",
        }
        if category_id:
            params["category_ids"] = category_id

        resp = requests.get(
            self.browse_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            },
            params=params,
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()

        year_str = str(year)
        # If the owner has recorded their coin's slab grade, use it to
        # restrict comps to equal-or-better examples in the same SKU family.
        owner_spec = self.parse_grade_spec(owned_grade_str) if owned_grade_str else None

        results: List[Dict] = []
        for item in data.get("itemSummaries", []):
            listing_title = item.get("title", "") or ""
            lower = listing_title.lower()

            # Year must appear in the title (rules out generic listings)
            if year_str not in listing_title:
                continue
            if raw_query:
                # Loose mode for sets / oddballs. Only reject damaged listings;
                # keep everything else the caller's query surfaced.
                if self._DAMAGED_RE.search(listing_title):
                    continue
            elif is_world:
                # Non-US/Canada coins are usually raw and titled without the
                # design name. Require denomination + year + country, reject
                # damaged/multi/banknote/sibling-country lots, skip the
                # graded/design/SMS gates.
                if not self._world_denom_in_title(denomination, lower):
                    continue
                if country:
                    needles = self._COUNTRY_SYNONYMS.get(country.lower(), [country.lower()])
                    if not any(n in lower for n in needles):
                        continue
                    excludes = self._COUNTRY_EXCLUDES.get(country.lower(), [])
                    if any(x in lower for x in excludes):
                        continue
                if self._DAMAGED_RE.search(listing_title):
                    continue
                if self._MULTI_RE.search(listing_title):
                    continue
                if self._BANKNOTE_RE.search(listing_title):
                    continue
            else:
                # Denomination and design must both be mentioned. Match on the
                # last non-digit word (with 's' stripped) rather than the full
                # phrase, so "1 Cent" matches "cent"/"cents", "1 Dollar" matches
                # "dollar", "Flying Goose" matches "goose", "Rock Dove" matches
                # "dove" — the way collectors actually title listings.
                if not self._phrase_in_title(denomination, lower):
                    continue
                if not self._phrase_in_title(design, lower):
                    continue
                # SMS vs Business Strike gate
                has_sms = bool(self._SMS_HINT_RE.search(listing_title))
                if is_sms and not has_sms:
                    continue
                if not is_sms and has_sms:
                    continue
                # Require a grading-service marker; reject "details" or damaged
                # slabs; reject multi-coin lots.
                if not self._GRADED_RE.search(listing_title):
                    continue
                if self._DAMAGED_RE.search(listing_title):
                    continue
                if self._MULTI_RE.search(listing_title):
                    continue
                # Apples-to-apples grade filter, when the owner has set one.
                if owner_spec and not self._listing_matches_spec(listing_title, owner_spec):
                    continue

            if len(results) >= limit:
                break

            price = item.get("price") or {}
            image = item.get("image") or {}
            thumbnails = item.get("thumbnailImages") or []
            thumb_url = image.get("imageUrl")
            if not thumb_url and thumbnails:
                thumb_url = thumbnails[0].get("imageUrl")

            price_val = _to_float(price.get("value"))
            shipping_val, shipping_free = _extract_shipping(item)
            total_val = None
            if price_val is not None and shipping_val is not None:
                total_val = price_val + shipping_val

            results.append({
                "item_id": item.get("itemId"),
                "title": listing_title,
                "price": price_val,
                "shipping": shipping_val,
                "shipping_free": shipping_free,
                "total": total_val,
                "currency": price.get("currency", "USD"),
                "condition": item.get("condition") or "Unknown",
                "buying_options": item.get("buyingOptions") or [],
                "url": item.get("itemWebUrl", ""),
                "thumbnail": thumb_url,
                "seller": (item.get("seller") or {}).get("username", ""),
            })

        self._fill_missing_shipping(results)
        results.sort(key=lambda r: (r.get("total") is None, r.get("total") or 0))
        return results


def _to_float(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _extract_shipping(item):
    """
    Pull shipping cost from an item summary or full item response.

    Returns (shipping_amount, is_free). Unknown returns (None, False).
    Free returns (0.0, True). A specific cost returns (amount, False).
    Accepts any option with a numeric shippingCost — FIXED, CALCULATED with
    a resolved value (present when the request carried a ZIP context), or
    FREE / zero cost.
    """
    for option in item.get("shippingOptions") or []:
        cost_type = (option.get("shippingCostType") or "").upper()
        cost = option.get("shippingCost") or {}
        val = _to_float(cost.get("value"))
        if val is not None:
            return (val, val == 0.0)
        if "FREE" in cost_type:
            return (0.0, True)
    return (None, False)
