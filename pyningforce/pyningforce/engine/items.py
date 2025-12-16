# engine/items.py
import json
from functools import lru_cache
from importlib.resources import files
from typing import Any, Dict, Optional


@lru_cache(maxsize=1)
def load_items() -> Dict[str, Dict[str, Any]]:
    """
    Load items.json as a dict mapping item_key -> profile.
    """
    p = files("pyningforce.content").joinpath("items.json")
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("items.json must be a JSON object mapping item_key -> profile")
    return data


def get_item_profile(item_key: Optional[str]) -> Dict[str, Any]:
    """
    Return a normalized item profile.

    Rules:
    - item_key is None/"" -> safe "Unknown Item" fallback
    - unknown item_key -> safe fallback using key as name
    - known item_key -> return profile with normalized fields
    """
    UNKNOWN = {
        "name": "Unknown Item",
        "type": "consumable",
        "range": 1,
        "target": "ally",
        "effect": {"kind": "none"},
    }

    if not item_key:
        return UNKNOWN

    items = load_items()
    prof = items.get(item_key)
    if prof is None:
        return {
            **UNKNOWN,
            "name": item_key,
        }

    # Normalize core fields with conservative defaults
    name = prof.get("name", item_key)
    itype = prof.get("type", "consumable")

    # "range" can be int; default 1
    try:
        rng = int(prof.get("range", 1) or 1)
    except Exception:
        rng = 1

    target = prof.get("target", "ally")  # e.g. "self", "ally", "enemy", "any"
    effect = prof.get("effect") or {"kind": "none"}

    # Ensure effect is dict
    if not isinstance(effect, dict):
        effect = {"kind": "none"}

    # Normalize common heal schema
    if effect.get("kind") == "heal":
        try:
            effect = {
                **effect,
                "amount": int(effect.get("amount", 0) or 0),
            }
        except Exception:
            effect = {**effect, "amount": 0}

    return {
        **prof,
        "name": name,
        "type": itype,
        "range": rng,
        "target": target,
        "effect": effect,
    }


def get_item_name(item_key: Optional[str]) -> str:
    if not item_key:
        return "None"
    prof = get_item_profile(item_key)
    return str(prof.get("name", item_key))


def get_effect_kind(item_key: Optional[str]) -> str:
    """
    Convenience helper for callers.
    """
    prof = get_item_profile(item_key)
    eff = prof.get("effect") or {}
    return str(eff.get("kind", "none"))
