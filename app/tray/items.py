"""What kind of food a menu item is, and its normal portion, from the recipe name alone.

The kind tells the leftover model how to judge an item (fill level of a bowl, count pieces,
area + height of a loose portion). The portion comes from the kitchen's `gramaz-pokrmu.csv`
and only helps the model with scale; macros always come from the recipe, never from grams.
"""

from __future__ import annotations

from functools import lru_cache
import re
import unicodedata

SOUP, COUNTABLE, BREAD, LOOSE = "soup", "countable", "bread", "loose"


def _plain(name: str) -> str:
    """Lowercase, no diacritics, no leading '*'/kitchen prefixes: '*CHLEB_chléb 0,12' -> 'chleb_chleb 0,12'."""
    s = unicodedata.normalize("NFKD", name.lower())
    return "".join(c for c in s if not unicodedata.combining(c)).lstrip("* ").strip()


# Order matters: first match wins.
_KIND_RULES: list[tuple[str, tuple[str, ...]]] = [
    (SOUP, ("polevka", "vyvar")),
    (BREAD, ("chleb", "rohlik", "banketka", "loupac", "loup_", "toust", "houska", "veka", "pecivo", "bageta",
             "kaiserka", "dalamanek")),
    (COUNTABLE, ("jablko", "banan", "hruska", "pomeranc", "mandarink", "kiwi", "broskev", "maslo", "flora",
                 "sunka", "syr ", "syr_", "tvarohac", "jogurt", "zerve", "pribinac", "dzem", "med ", "vejce",
                 "piskot", "susenk", "sipping", "nutridrink", " ks", "1ks", "2ks")),
]


def item_kind(name: str) -> str:
    s = _plain(name) + " "
    if "pomazank" in s:  # spreads are scooped, not counted
        return LOOSE
    for kind, keys in _KIND_RULES:
        if any(k in s for k in keys):
            return kind
    return LOOSE


# (keywords, portion) from gramaz-pokrmu.csv; first match wins.
_PORTIONS: list[tuple[tuple[str, ...], str]] = [
    (("polevka",), "200 ml"),
    (("bramborova kase",), "300 g"),
    (("brambor",), "200 g"),
    (("ryze",), "200 g"),
    (("testovin", "specle", "nudle"), "200 g"),
    (("knedlik",), "120 g"),
    (("file",), "150 g"),
    (("gulas", "perkelt"), "250 g"),
    (("pecene kure", "kure pecene"), "260 g"),
    (("karbanatek", "karbenatek"), "150 g"),
    (("sekana",), "120 g"),
    (("vepr",), "85-95 g meat"),
    (("kure", "kureci", "drubez", "jatra"), "80-90 g meat"),
    (("kruti",), "70-80 g meat"),
    (("hovez",), "50 g meat"),
    (("omack",), "200 g"),
    (("kapusta", "spenat", "zelenina", "mrkev", "fazolk"), "150 g"),
    (("salat", "kompot"), "120 g"),
    (("pomazank",), "50 g"),
    (("rohlik",), "40 g per piece"),
    (("banketka",), "20 g"),
    (("chleb", "toust"), "120 g (about 2 slices)"),
]


@lru_cache(maxsize=1)
def _iris_portion_rules() -> tuple[tuple[str, str], ...]:
    """Load additional dish portion norms from IRIS SQL Kitchen.PortionWeight (fallback: empty)."""
    try:
        from app.tray.menu import portion_weights

        rules: list[tuple[str, str]] = []
        for _group, dish, gramaz in portion_weights():
            key = _plain(dish)
            m = re.search(r"(\d+(?:\s*-\s*\d+)?)\s*(ml|g)\b", _plain(gramaz))
            if key and m:
                rules.append((key, f"{m.group(1).replace(' ', '')} {m.group(2)}"))
        return tuple(rules)
    except Exception:
        return ()


def planned_portion(name: str) -> str | None:
    s = _plain(name)
    m = re.search(r"(\d+)\s*g\b", s)
    if m:
        return f"{m.group(1)} g"
    m = re.search(r"(\d+)\s*ks\b", s)
    if m:
        return f"{m.group(1)} pieces"
    for keys, portion in _PORTIONS:
        if any(k in s for k in keys):
            return portion
    for key, portion in _iris_portion_rules():
        if key in s:
            return portion
    return None


def planned_portion_amount(name: str) -> dict | None:
    """The normal portion as a number the nurse can correct in: {"amount": 90.0, "unit": "g"}.

    Ranges take the midpoint ("85-95 g meat" -> 90 g), soups stay in ml, a piece count multiplies a
    per-piece portion ("rohlík 1 ks" -> 40 g). None when the portion is unknown (e.g. fruit)."""
    s = _plain(name)
    m = re.search(r"(\d+)\s*g\b", s)
    if m:
        return {"amount": float(m.group(1)), "unit": "g"}
    pieces = re.search(r"(\d+)\s*ks\b", s)
    for keys, portion in _PORTIONS:
        if any(k in s for k in keys):
            nums = [float(x) for x in re.findall(r"\d+", portion)]
            if not nums:
                return None
            amount = (nums[0] + nums[1]) / 2 if "-" in portion and len(nums) > 1 else nums[0]
            if "per piece" in portion:
                amount *= int(pieces.group(1)) if pieces else 1
            return {"amount": amount, "unit": "ml" if "ml" in portion else "g"}
    for key, portion in _iris_portion_rules():
        if key in s:
            nums = [float(x) for x in re.findall(r"\d+", portion)]
            if nums:
                amount = (nums[0] + nums[1]) / 2 if "-" in portion and len(nums) > 1 else nums[0]
                return {"amount": amount, "unit": "ml" if "ml" in portion else "g"}
    return None


def display_name(name: str) -> str:
    """'*CHLEB_chléb 0,12' -> 'chléb 0,12', '*polévka květáková jemná N' -> 'polévka květáková jemná N'."""
    s = name.lstrip("* ").strip()
    if "_" in s and s.split("_", 1)[0].isupper():
        s = s.split("_", 1)[1]
    return s
