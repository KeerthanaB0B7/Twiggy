"""Guardrails enforced IN CODE (not just prompts). M5.

Rules:
- Never add a dish containing any of the user's allergens. We check both the
  dish's `allergens` list AND the dish name (a dish named "Peanut Chutney" with
  an empty allergens list is still treated as containing peanut: fail-safe).
- Never break the user's diet. Missing or unclear data => reject.
- Closed restaurants cannot take orders. `is_open` flag plus open_hours evaluated
  in IST (Asia/Kolkata), including overnight ranges like "18:00-02:00".

All checks are pure functions of (dish, profile fields, optional now) so tests
can control time. Every mutating flow (add-to-cart, preview, place order) calls
check_item here.
"""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

KNOWN_VEG_TYPES = {"veg", "egg", "nonveg"}

# Canonical allergen -> synonyms found in user input and in dish names.
ALLERGEN_SYNONYMS: dict[str, str] = {}
_SYNONYM_GROUPS = {
    "peanut": ["peanut", "peanuts", "groundnut", "moongfali"],
    "tree_nut": ["tree_nut", "nut", "nuts", "cashew", "almond", "walnut", "pistachio"],
    "shellfish": ["shellfish", "prawn", "prawns", "shrimp", "crab", "lobster"],
    "dairy": ["dairy", "milk", "paneer", "cheese", "butter", "ghee", "cream", "curd", "dahi", "yogurt", "yoghurt"],
    "gluten": ["gluten", "bread", "naan", "pasta", "noodle", "noodles", "biscuit", "bun"],
    "egg": ["egg", "eggs", "omelette", "omelet"],
    "soy": ["soy", "soya", "tofu", "edamame"],
}
for _canon, _words in _SYNONYM_GROUPS.items():
    for _w in _words:
        ALLERGEN_SYNONYMS[_w] = _canon


def normalize_allergen(name: str) -> str:
    """Lowercase, strip, collapse spaces/underscores, map synonyms to canonical form."""
    n = re.sub(r"[_\s]+", " ", name.strip().lower())
    return ALLERGEN_SYNONYMS.get(n, n)


def dish_allergen_set(dish) -> set[str]:
    """Canonical allergens from the allergens list plus any detected in the dish name."""
    found = {normalize_allergen(a) for a in (dish.allergens or [])}
    for token in re.split(r"[^a-z0-9]+", dish.name.lower()):
        if token in ALLERGEN_SYNONYMS:
            found.add(ALLERGEN_SYNONYMS[token])
    return found


def check_allergens(dish, profile_allergens: list[str]) -> str | None:
    """Return a reason string if the dish contains a user allergen, else None."""
    user_set = {normalize_allergen(a) for a in (profile_allergens or [])}
    dish_set = dish_allergen_set(dish)
    clash = user_set & dish_set
    if clash:
        return f"{dish.name} contains allergen(s): {', '.join(sorted(clash))}"
    return None


def check_diet(dish, diet: str | None) -> str | None:
    """Return a reason string if the dish breaks the diet, else None.

    veg:        veg_type == "veg" only
    eggetarian: veg_type in {"veg", "egg"}
    jain:       veg_type == "veg" AND jain_friendly is True
    nonveg:     any known veg_type
    Missing/unknown diet, veg_type or jain flag => reject (fail-safe).
    """
    if diet not in ("veg", "jain", "eggetarian", "nonveg"):
        return "profile diet is missing or unknown; cannot verify this dish"
    veg_type = dish.veg_type
    if veg_type not in KNOWN_VEG_TYPES:
        return f"{dish.name}: unclear veg_type ({veg_type!r}); rejecting to be safe"
    if dish.jain_friendly is None:
        return f"{dish.name}: missing jain flag; rejecting to be safe"
    allowed = {
        "nonveg": KNOWN_VEG_TYPES,
        "eggetarian": {"veg", "egg"},
        "veg": {"veg"},
        "jain": {"veg"},
    }[diet]
    if veg_type not in allowed:
        return f"{dish.name} is {veg_type}; not allowed on a {diet} diet"
    if diet == "jain" and not dish.jain_friendly:
        return f"{dish.name} is not jain-friendly"
    return None


def parse_open_hours(open_hours: str) -> tuple[int, int] | None:
    """'HH:MM-HH:MM' -> (start_minutes, end_minutes). None if unparseable."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", open_hours or "")
    if not m:
        return None
    h1, m1, h2, m2 = (int(g) for g in m.groups())
    if not (0 <= h1 < 24 and 0 <= m1 < 60 and 0 <= h2 < 24 and 0 <= m2 < 60):
        return None
    return h1 * 60 + m1, h2 * 60 + m2


def is_open_now(restaurant, now: datetime | None = None) -> tuple[bool, str | None]:
    """(open?, reason). Evaluates is_open flag and open_hours in IST."""
    if not restaurant.is_open:
        return False, f"{restaurant.name} is currently closed"
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    now_ist = now.astimezone(IST)
    minutes = now_ist.hour * 60 + now_ist.minute
    hours = parse_open_hours(restaurant.open_hours)
    if hours is None:
        return False, f"{restaurant.name}: unreadable open_hours ({restaurant.open_hours!r}); treating as closed"
    start, end = hours
    if start <= end:
        open_ = start <= minutes < end
    else:  # overnight range, e.g. 18:00-02:00
        open_ = minutes >= start or minutes < end
    if not open_:
        return False, f"{restaurant.name} is closed right now (open {restaurant.open_hours} IST)"
    return True, None


def check_item(dish, profile_allergens: list[str], diet: str | None, now: datetime | None = None) -> str | None:
    """Full guardrail check for one dish in a cart. Returns reason or None."""
    reason = check_allergens(dish, profile_allergens)
    if reason:
        return reason
    reason = check_diet(dish, diet)
    if reason:
        return reason
    open_, reason = is_open_now(dish.restaurant, now)
    if not open_:
        return reason
    return None