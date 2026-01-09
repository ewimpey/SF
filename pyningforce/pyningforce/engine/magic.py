import json
from functools import lru_cache
from importlib.resources import files
from typing import Any, Dict, Optional


@lru_cache(maxsize=1)
def load_spells() -> Dict[str, Dict[str, Any]]:
    p = files("pyningforce.content").joinpath("spells.json")
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("spells.json must be a JSON object mapping spell_key -> profile")
    return data


def get_spell_profile(spell_key: Optional[str]) -> Dict[str, Any]:
    UNKNOWN = {
        "name": "Unknown Spell",
        "target": "enemy",
        "range": 1,
        "mp_cost": 0,
        "effect": {"kind": "none"},
    }
    if not spell_key:
        return UNKNOWN

    spells = load_spells()
    prof = spells.get(spell_key)

    # If not found directly, check if it's a hierarchical spell family
    # For backward compatibility, treat "heal" as "heal level 1", "blaze" as "blaze level 1"
    if prof is None:
        return {**UNKNOWN, "name": spell_key}

    # Check if this is a hierarchical spell (has "levels" key)
    if "levels" in prof:
        # Default to level 1 for backward compatibility
        level_data = prof.get("levels", {}).get("1")
        if level_data:
            # Return level 1 data with the family name
            return get_spell_level_profile(spell_key, 1)
        else:
            return {**UNKNOWN, "name": spell_key}

    # normalize
    name = prof.get("name", spell_key)
    target = prof.get("target", "enemy")

    try:
        rng = int(prof.get("range", 1) or 1)
    except Exception:
        rng = 1

    try:
        mp_cost = int(prof.get("mp_cost", 0) or 0)
    except Exception:
        mp_cost = 0

    effect = prof.get("effect") or {"kind": "none"}
    if not isinstance(effect, dict):
        effect = {"kind": "none"}

    # normalize heal
    if effect.get("kind") == "heal":
        try:
            effect = {**effect, "amount": int(effect.get("amount", 0) or 0)}
        except Exception:
            effect = {**effect, "amount": 0}

    # normalize damage (supports list of amounts)
    if effect.get("kind") == "damage":
        amounts = effect.get("amounts")
        if isinstance(amounts, list) and amounts:
            try:
                amounts = [int(x) for x in amounts]
            except Exception:
                amounts = []
        else:
            # fallback: allow "amount" as a single int
            try:
                single = int(effect.get("amount", 0) or 0)
            except Exception:
                single = 0
            amounts = [single] if single else []
        effect = {**effect, "amounts": amounts}

    return {
        **prof,
        "name": name,
        "target": target,
        "range": rng,
        "mp_cost": mp_cost,
        "effect": effect,
    }


def get_spell_name(spell_key: Optional[str]) -> str:
    if not spell_key:
        return "None"
    return str(get_spell_profile(spell_key).get("name", spell_key))


# ==================== HIERARCHICAL SPELL SYSTEM ====================

def get_spell_family_data(family_key: str) -> Optional[Dict[str, Any]]:
    """Get the complete family data from spells.json."""
    spells = load_spells()
    return spells.get(family_key)


def get_spell_level_profile(family_key: str, level: int) -> Dict[str, Any]:
    """Get profile for a specific spell level from a family."""
    UNKNOWN = {
        "name": "Unknown Spell",
        "target": "enemy",
        "range": 1,
        "mp_cost": 0,
        "effect": {"kind": "none"},
    }

    family_data = get_spell_family_data(family_key)
    if not family_data:
        return UNKNOWN

    levels = family_data.get("levels", {})
    level_data = levels.get(str(level))

    if not level_data:
        return {**UNKNOWN, "name": f"{family_data.get('name', family_key)} L{level}"}

    # Normalize the level data (same as get_spell_profile)
    name = family_data.get("name", family_key)
    target = level_data.get("target", "enemy")

    try:
        rng = int(level_data.get("range", 1) or 1)
    except Exception:
        rng = 1

    try:
        mp_cost = int(level_data.get("mp_cost", 0) or 0)
    except Exception:
        mp_cost = 0

    effect = level_data.get("effect") or {"kind": "none"}
    if not isinstance(effect, dict):
        effect = {"kind": "none"}

    # Normalize heal
    if effect.get("kind") == "heal":
        try:
            effect = {**effect, "amount": int(effect.get("amount", 0) or 0)}
        except Exception:
            effect = {**effect, "amount": 0}

    # Normalize damage
    if effect.get("kind") == "damage":
        amounts = effect.get("amounts")
        if isinstance(amounts, list) and amounts:
            try:
                amounts = [int(x) for x in amounts]
            except Exception:
                amounts = []
        else:
            try:
                single = int(effect.get("amount", 0) or 0)
            except Exception:
                single = 0
            amounts = [single] if single else []
        effect = {**effect, "amounts": amounts}

    return {
        **level_data,
        "name": name,
        "target": target,
        "range": rng,
        "mp_cost": mp_cost,
        "effect": effect,
        "fx": level_data.get("fx", ""),
    }


def get_available_families(unit) -> list[str]:
    """Get list of spell families the unit can cast."""
    spell_families = getattr(unit, "spell_families", {})
    return list(spell_families.keys())


def get_unlocked_levels(unit, family_key: str) -> list[int]:
    """Get list of unlocked levels for a spell family."""
    spell_families = getattr(unit, "spell_families", {})
    if family_key not in spell_families:
        return []

    unlocked = spell_families[family_key].get("unlocked_levels", [])
    return sorted([int(lvl) for lvl in unlocked])


def get_family_display_name(family_key: str) -> str:
    """Get display name for a spell family."""
    family_data = get_spell_family_data(family_key)
    if family_data:
        return family_data.get("name", family_key)
    return family_key
