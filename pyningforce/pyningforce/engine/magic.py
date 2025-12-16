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
    if prof is None:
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
