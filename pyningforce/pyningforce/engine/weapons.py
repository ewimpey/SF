import json
from functools import lru_cache
from importlib.resources import files
from typing import Any, Dict

@lru_cache(maxsize=1)
def load_weapons() -> Dict[str, Dict[str, Any]]:
    p = files("pyningforce.content").joinpath("weapons.json")
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("weapons.json must be a JSON object mapping weapon_key -> profile")
    return data

def get_weapon_profile(weapon_key: str | None) -> Dict[str, Any]:
    """
    Return a normalized weapon profile.

    Rules:
    - weapon_key is None/"" -> UNARMED (manhattan distance 1, no bonuses)
    - unknown weapon_key -> safe fallback (use key as name, unarmed range, no bonuses)
    - known weapon_key -> use weapons.json data, normalize bonuses
    """
    # Unarmed fallback: still attack at manhattan distance 1 (orthogonal adjacent)
    UNARMED = {
        "name": "Unarmed",
        "dists": [1],
        "bonuses": {"attack": 0, "defense": 0, "agility": 0, "move": 0},
    }

    if not weapon_key:
        return UNARMED

    weapons = load_weapons()
    prof = weapons.get(weapon_key)
    if prof is None:
        # Unknown weapon key: don't crash, but don't grant weird bonuses.
        # Treat as unarmed range so gameplay continues, and show the key in UI.
        return {
            "name": weapon_key,
            "dists": [1],
            "bonuses": {"attack": 0, "defense": 0, "agility": 0, "move": 0},
        }

    # Normalize bonuses with defaults
    bonuses = prof.get("bonuses") or {}
    norm_bonuses = {
        "attack": int(bonuses.get("attack", 0) or 0),
        "defense": int(bonuses.get("defense", 0) or 0),
        "agility": int(bonuses.get("agility", 0) or 0),
        "move": int(bonuses.get("move", 0) or 0),
    }

    # Normalize dists (ensure list of ints)
    dists_raw = prof.get("dists", [1]) or [1]
    dists = [int(d) for d in dists_raw]

    return {
        **prof,
        "name": prof.get("name", weapon_key),
        "dists": dists,
        "bonuses": norm_bonuses,
    }


def get_bonus(prof: Dict[str, Any], stat: str) -> int:
    bonuses = prof.get("bonuses") or {}
    try:
        return int(bonuses.get(stat, 0))
    except Exception:
        return 0

def get_weapon_name(weapon_key: str | None) -> str:
    if not weapon_key:
        return "None"
    prof = get_weapon_profile(weapon_key)
    return prof.get("name", weapon_key)
