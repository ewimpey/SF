# pyningforce/engine/saveio.py
from __future__ import annotations

import shutil
from typing import Optional
import json
import os
import time
from dataclasses import asdict, is_dataclass
from collections import deque
from typing import Any, Optional, Tuple, List

from .state import GameState, start_battle
from .grid import Grid
from .models import Unit

SAVE_VERSION = 1

# Keep it simple for now (dev-friendly). You can move to user-home later.
DEFAULT_SAVE_DIR = os.path.join(os.getcwd(), "saves")

def list_profiles(save_dir: str = DEFAULT_SAVE_DIR) -> list[str]:
    """
    Return profile names based on {profile}.json files in save_dir.
    Ignores .tmp and .bak files.
    """
    if not os.path.isdir(save_dir):
        return []

    out: list[str] = []
    for name in os.listdir(save_dir):
        if not name.endswith(".json"):
            continue
        if name.endswith(".json.tmp"):
            continue
        # Ignore backups like M.json.bak1 (those won't end with .json anyway, but safe)
        if ".bak" in name:
            continue

        profile = name[:-5]  # strip .json
        if profile:
            out.append(profile)

    out.sort(key=str.lower)
    return out


def sanitize_profile_name(raw: str) -> str:
    """
    Keep it kid-proof: letters/numbers/_/-, max length.
    """
    raw = (raw or "").strip()
    keep = []
    for ch in raw:
        if ch.isalnum() or ch in ("_", "-"):
            keep.append(ch)
    name = "".join(keep)[:16]
    return name


def profile_exists(profile: str, save_dir: str = DEFAULT_SAVE_DIR) -> bool:
    path = os.path.join(save_dir, f"{profile}.json")
    return os.path.exists(path)

MAX_BACKUPS = 5

def _rotate_backups(path: str, max_backups: int = MAX_BACKUPS) -> None:
    """
    Rotate:
      path.bak4 -> path.bak5
      ...
      path.bak1 -> path.bak2
      path      -> path.bak1
    """
    if max_backups <= 0:
        return

    # oldest to newest
    for i in range(max_backups, 1, -1):
        src = f"{path}.bak{i-1}"
        dst = f"{path}.bak{i}"
        if os.path.exists(src):
            os.replace(src, dst)

    # main -> bak1
    if os.path.exists(path):
        os.replace(path, f"{path}.bak1")


def rollback_profile(profile: str, steps: int = 1, save_dir: str = DEFAULT_SAVE_DIR) -> str:
    """
    Restore from backups. steps=1 restores .bak1, steps=2 restores .bak2, etc.
    Returns the restored file path.
    """
    steps = max(1, int(steps))
    path = os.path.join(save_dir, f"{profile}.json")
    bak = f"{path}.bak{steps}"
    if not os.path.exists(bak):
        raise FileNotFoundError(f"No backup found: {bak}")

    # rotate current main to bak1 before rollback (extra safety)
    _rotate_backups(path, max_backups=MAX_BACKUPS)

    os.replace(bak, path)
    return path


# -------------------------
# Helpers: JSON-safe encoding
# -------------------------

def _as_xy(v: Any) -> Optional[list[int]]:
    if v is None:
        return None
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return [int(v[0]), int(v[1])]
    return None


def _from_xy(v: Any) -> Optional[tuple[int, int]]:
    if v is None:
        return None
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return (int(v[0]), int(v[1]))
    return None


def unit_to_dict(u: Unit) -> dict[str, Any]:
    # Explicit list so you don’t accidentally serialize pygame stuff later
    return {
        "id": u.id,
        "team": u.team,
        "name": u.name,
        "class_name": getattr(u, "class_name", ""),
        "sprite": getattr(u, "sprite", None),
        "fx": getattr(u, "fx", None),

        "x": int(u.x),
        "y": int(u.y),
        "alive": bool(getattr(u, "alive", True)),

        "level": int(getattr(u, "level", 1)),
        "exp": int(getattr(u, "exp", 0)),

        # current stats (authoritative)
        "hp": int(u.hp),
        "mp": int(u.mp),
        "max_hp": int(u.max_hp),
        "max_mp": int(u.max_mp),
        "attack": int(u.attack),
        "defense": int(u.defense),
        "agility": int(u.agility),
        "move": int(u.move),

        # base stats (optional but useful, since you already track weapon bonus layering)
        "base_attack": int(getattr(u, "base_attack", u.attack)),
        "base_defense": int(getattr(u, "base_defense", u.defense)),
        "base_agility": int(getattr(u, "base_agility", u.agility)),
        "base_move": int(getattr(u, "base_move", u.move)),

        "equipped_weapon": getattr(u, "equipped_weapon", None),
        "inventory": list(getattr(u, "inventory", []) or []),
        "spells": list(getattr(u, "spells", []) or []),

        # Hierarchical spell system
        "spell_families": dict(getattr(u, "spell_families", {}) or {}),
        "spell_learns": {str(lvl): learns for lvl, learns in (getattr(u, "spell_learns", {}) or {}).items()},

        # JSON can't store sets
        "move_modes": sorted(list(getattr(u, "move_modes", set()) or [])),

        # growth is safe to persist (future level-ups)
        "growth": dict(getattr(u, "growth", {}) or {}),

        # Buff/debuff system and status effects
        "stat_modifiers": dict(getattr(u, "stat_modifiers", {}) or {}),
        "status_effects": list(getattr(u, "status_effects", []) or []),
    }


def unit_from_dict(d: dict[str, Any]) -> Unit:
    # Hierarchical spell system - convert string keys to int
    spell_families = dict(d.get("spell_families", {}) or {})
    spell_learns_data = d.get("spell_learns", {}) or {}
    spell_learns = {}
    for level_str, learns in spell_learns_data.items():
        spell_learns[int(level_str)] = learns

    # Migrate old save files: move weapon field to inventory if present
    inventory = list(d.get("inventory", []) or [])
    old_weapon = d.get("weapon")
    equipped_weapon = d.get("equipped_weapon")

    # If old save has weapon field but not equipped_weapon, migrate it
    if old_weapon and not equipped_weapon:
        # Add old weapon to inventory if not already there
        if old_weapon not in inventory:
            inventory.insert(0, old_weapon)
        equipped_weapon = old_weapon

    # Construct Unit directly from saved truth (no roster template)
    u = Unit(
        id=str(d["id"]),
        team=str(d["team"]),
        name=str(d.get("name", "Unit")),
        class_name=str(d.get("class_name", "")),
        sprite=d.get("sprite", None),
        equipped_weapon=equipped_weapon,
        inventory=inventory,
        spells=list(d.get("spells", []) or []),
        spell_families=spell_families,
        spell_learns=spell_learns,
        x=int(d.get("x", 0)),
        y=int(d.get("y", 0)),
        agility=int(d.get("agility", 1)),
        move=int(d.get("move", 5)),
        attack=int(d.get("attack", 1)),
        defense=int(d.get("defense", 1)),
        max_hp=int(d.get("max_hp", 10)),
        max_mp=int(d.get("max_mp", 0)),
        move_modes=set(d.get("move_modes", ["ground"]) or ["ground"]),
        fx=d.get("fx", None),
        level=int(d.get("level", 1)),
        exp=int(d.get("exp", 0)),
        growth=dict(d.get("growth", {}) or {}),
    )

    # current pools
    u.hp = int(d.get("hp", u.max_hp))
    u.mp = int(d.get("mp", u.max_mp))

    # base stats (if present)
    u.base_attack = int(d.get("base_attack", u.attack))
    u.base_defense = int(d.get("base_defense", u.defense))
    u.base_agility = int(d.get("base_agility", u.agility))
    u.base_move = int(d.get("base_move", u.move))

    u.alive = bool(d.get("alive", True))

    # Restore buff/debuff modifiers and status effects
    u.stat_modifiers = dict(d.get("stat_modifiers", {}) or {})
    u.status_effects = list(d.get("status_effects", []) or [])

    return u


def gamestate_to_dict(gs: GameState, map_name: str) -> dict[str, Any]:
    return {
        "version": SAVE_VERSION,
        "saved_at": int(time.time()),
        "map_name": map_name,

        "grid": {
            "w": int(gs.grid.w),
            "h": int(gs.grid.h),
            "tiles": gs.grid.tiles,
        },

        "units": [unit_to_dict(u) for u in gs.units],

        # Turn system
        "turn_queue": list(getattr(gs, "turn_queue", deque()) or []),
        "current_unit_id": getattr(gs, "current_unit_id", None),
        "last_round_last_unit_id": getattr(gs, "last_round_last_unit_id", None),

        # Phase/UI state (safe-phase only, but still restore it)
        "phase": getattr(gs, "phase", "move_select"),
        "message": getattr(gs, "message", ""),

        "cursor": _as_xy(getattr(gs, "cursor", None)),
        "preview_pos": _as_xy(getattr(gs, "preview_pos", None)),

        "menu_index": int(getattr(gs, "menu_index", 0)),
        "item_index": int(getattr(gs, "item_index", 0)),
        "spell_index": int(getattr(gs, "spell_index", 0)),

        "item_key": getattr(gs, "item_key", None),
        "spell_key": getattr(gs, "spell_key", None),

        "target_positions": [list(p) for p in (getattr(gs, "target_positions", []) or [])],
        "target_index": int(getattr(gs, "target_index", 0)),

        "winner": getattr(gs, "winner", None),

        # Explore/inspect extras (optional, but cheap)
        "inspected_unit_id": getattr(gs, "inspected_unit_id", None),
        "explore_prev_phase": getattr(gs, "explore_prev_phase", None),
        "explore_prev_cursor": _as_xy(getattr(gs, "explore_prev_cursor", None)),
        "explore_prev_preview": _as_xy(getattr(gs, "explore_prev_preview", None)),
    }


def gamestate_from_dict(d: dict[str, Any]) -> tuple[str, GameState]:
    ver = int(d.get("version", 0))
    if ver != SAVE_VERSION:
        raise ValueError(f"Unsupported save version {ver}; expected {SAVE_VERSION}")

    map_name = str(d.get("map_name", "map01.json"))

    g = d.get("grid") or {}
    grid = Grid(w=int(g["w"]), h=int(g["h"]), tiles=g["tiles"])

    units = [unit_from_dict(u) for u in (d.get("units") or [])]
    gs = GameState(grid=grid, units=units)

    # Turn system
    gs.turn_queue = deque(list(d.get("turn_queue") or []))
    gs.current_unit_id = d.get("current_unit_id", None)
    gs.last_round_last_unit_id = d.get("last_round_last_unit_id", None)

    # UI/phase
    gs.phase = str(d.get("phase", "move_select"))
    gs.message = str(d.get("message", ""))

    gs.cursor = _from_xy(d.get("cursor")) or (0, 0)
    gs.preview_pos = _from_xy(d.get("preview_pos"))

    gs.menu_index = int(d.get("menu_index", 0))
    gs.item_index = int(d.get("item_index", 0))
    gs.spell_index = int(d.get("spell_index", 0))

    gs.item_key = d.get("item_key", None)
    gs.spell_key = d.get("spell_key", None)

    gs.target_positions = [ (int(p[0]), int(p[1])) for p in (d.get("target_positions") or []) ]
    gs.target_index = int(d.get("target_index", 0))

    gs.winner = d.get("winner", None)

    # Explore/inspect extras
    gs.inspected_unit_id = d.get("inspected_unit_id", None)
    gs.explore_prev_phase = d.get("explore_prev_phase", None)
    gs.explore_prev_cursor = _from_xy(d.get("explore_prev_cursor"))
    gs.explore_prev_preview = _from_xy(d.get("explore_prev_preview"))

    # Let normal engine flow recompute ranges on next frame, but we can be nice:
    gs.move_targets = []
    gs.attack_targets = []
    gs.attack_area = []

    return map_name, gs


# -------------------------
# File IO (atomic write)
# -------------------------

def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def save_battle_snapshot(profile: str, gs: GameState, map_name: str, save_dir: str = DEFAULT_SAVE_DIR) -> str:
    _ensure_dir(save_dir)
    path = os.path.join(save_dir, f"{profile}.json")
    tmp = path + ".tmp"

    payload = gamestate_to_dict(gs, map_name)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    os.replace(tmp, path)
    return path


def load_battle_snapshot(profile: str, save_dir: str = DEFAULT_SAVE_DIR) -> tuple[str, GameState]:
    path = os.path.join(save_dir, f"{profile}.json")
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    return gamestate_from_dict(payload)

def save_profile(
    profile: str,
    gs: GameState,
    map_name: str,
    campaign: Optional[dict] = None,
    save_dir: str = DEFAULT_SAVE_DIR,
    save_snapshot: bool = True
) -> str:
    _ensure_dir(save_dir)
    path = os.path.join(save_dir, f"{profile}.json")
    tmp = path + ".tmp"

    # Preserve existing campaign if not provided
    prev_campaign = None
    if campaign is None and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                prev = json.load(f)
            prev_campaign = prev.get("campaign")
        except Exception:
            prev_campaign = None

    profile_units = [u for u in gs.units if u.team == "blue"]

    payload = {
        "version": SAVE_VERSION,
        "profile": profile,
        "campaign": campaign if campaign is not None else (prev_campaign or {"chapter0_index": 0}),
        "profile_roster": {"units": [unit_to_dict(u) for u in profile_units]},
    }

    # Only include battle_snapshot if requested
    if save_snapshot:
        payload["battle_snapshot"] = gamestate_to_dict(gs, map_name)

    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    os.replace(tmp, path)
    return path


def load_profile(profile: str, save_dir: str = DEFAULT_SAVE_DIR) -> tuple[list[Unit], dict, Optional[tuple[str, GameState]]]:
    path = os.path.join(save_dir, f"{profile}.json")
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    ver = int(payload.get("version", 0))
    if ver != SAVE_VERSION:
        raise ValueError(f"Unsupported save version {ver}; expected {SAVE_VERSION}")

    campaign = payload.get("campaign") or {"chapter0_index": 0}

    pr = payload.get("profile_roster") or {}
    units_raw = pr.get("units") or []
    profile_units = [unit_from_dict(u) for u in units_raw]

    # Sanitize units saved during battle:
    # Heal all units, clear battle-specific state, reset positions to overworld-safe values
    for u in profile_units:
        # Full heal
        u.hp = u.max_hp
        u.mp = u.max_mp
        # Clear battle effects
        u.stat_modifiers = {}
        u.status_effects = []
        # Reset position to safe overworld value (will be overridden by overworld placement)
        u.x = 0
        u.y = 0

    # Ignore battle_snapshot - always start from overworld
    # This prevents crashes from mid-battle saves and provides consistent UX
    return profile_units, campaign, None
