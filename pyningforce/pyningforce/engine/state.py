import random
import json
from collections import deque
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict, Any
from importlib.resources import files

from .models import Unit
from .grid import Grid
from ..dataio.loader import load_map_json
from .leveling import apply_start_level


ENGINE_DEFAULTS = {
    "agility": 5, "move": 4, "attack": 7, "defense": 2,
    "max_hp": 20, "max_mp": 0,
    "level": 1, "exp": 0,
}

def manhattan(a: Tuple[int,int], b: Tuple[int,int]) -> int:
    return abs(a[0]-b[0]) + abs(a[1]-b[1])

def load_roster():
    p = files("pyningforce.content").joinpath("roster.json")
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)  # list of dicts

@dataclass
class GameState:
    grid: Grid
    units: List[Unit] = field(default_factory=list)
    winner: Optional[str] = None

    # Turn system
    turn_queue: deque = field(default_factory=deque)
    current_unit_id: Optional[str] = None
    last_round_last_unit_id: Optional[str] = None

    # UI-ish state
    phase: str = "move_select"
    move_targets: List[Tuple[int,int]] = field(default_factory=list)
    attack_targets: List[Tuple[int,int]] = field(default_factory=list)
    message: str = "Battle start"
    cursor: Tuple[int,int] = (0,0)

    battle_log: List[str] = field(default_factory=list)
    
    # explore and inspect
    explore_prev_phase: Optional[str] = None
    explore_prev_cursor: Optional[Tuple[int,int]] = None
    explore_prev_preview: Optional[Tuple[int,int]] = None

    inspected_unit_id: Optional[str] = None

    # menu & target
    menu_index: int = 0
    item_key: Optional[str] = None

    spell_key: Optional[str] = None
    spell_index: int = 0
    spell_family: Optional[str] = None  # Selected family for hierarchical menu
    spell_level: int = 1                 # Selected level within family
    spell_level_index: int = 0           # Cursor for level selection menu


    target_positions: List[Tuple[int,int]] = field(default_factory=list)
    target_index: int = 0

    

    # attack preview
    attack_area: List[Tuple[int,int]] = field(default_factory=list)


    # preview
    preview_pos: Optional[Tuple[int,int]] = None
    start_pos: Optional[Tuple[int,int]] = None

    def log(self, text: str):
        self.battle_log.append(text)
        if len(self.battle_log) > 50:
            self.battle_log = self.battle_log[-50:]
        self.message = text

    # ---- helpers ----
    def unit_by_id(self, uid: str) -> Optional[Unit]:
        for u in self.units:
            if u.id == uid and u.alive:
                return u
        return None

    def unit_at(self, x: int, y: int) -> Optional[Unit]:
        for u in self.units:
            if u.alive and u.x == x and u.y == y:
                return u
        return None

    def living(self) -> List[Unit]:
        return [u for u in self.units if u.alive]

    def team_units(self, team: str) -> List[Unit]:
        return [u for u in self.units if u.alive and u.team == team]

    def current_unit(self) -> Optional[Unit]:
        return self.unit_by_id(self.current_unit_id) if self.current_unit_id else None

    def remove_dead_from_queue(self):
        if not self.turn_queue:
            return
        alive_ids = {u.id for u in self.living()}
        self.turn_queue = deque([uid for uid in self.turn_queue if uid in alive_ids])

    def init_round_queue(self):
        alive_ids = [u.id for u in self.living()]
        random.shuffle(alive_ids)
        if self.last_round_last_unit_id and alive_ids and alive_ids[0] == self.last_round_last_unit_id and len(alive_ids) > 1:
            alive_ids = alive_ids[1:] + alive_ids[:1]
        self.turn_queue = deque(alive_ids)

    def advance_turn(self):
        if self.winner:
            return
        self.remove_dead_from_queue()
        while True:
            if not self.turn_queue:
                if self.current_unit_id is not None:
                    self.last_round_last_unit_id = self.current_unit_id
                self.init_round_queue()
                if not self.turn_queue:
                    break
            uid = self.turn_queue.popleft()
            u = self.unit_by_id(uid)
            if u:
                self.current_unit_id = uid
                self.move_targets = []
                self.attack_targets = []
                self.attack_area = []  
                self.spell_key = None
                self.spell_index = 0
                self.target_positions = []
                self.target_index = 0
                self.phase = "move_select"
                self.cursor = (u.x, u.y)
                self.start_pos = (u.x, u.y)
                self.preview_pos = (u.x, u.y)
                self.menu_index = 0
                self.log(f"{u.name}'s turn.")
                break

    def check_win(self):
        if not self.team_units("blue"):
            self.winner = "red"
            # Note: Message handled in BattleScene after auto-save
        elif not self.team_units("red"):
            self.winner = "blue"
            # Note: Message handled in BattleScene

def load_roster() -> List[Dict[str, Any]]:
    p = files("pyningforce.content").joinpath("roster.json")
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("roster.json must be a JSON array")
    return data

def _unit_from_roster(uid: str, team: str, spawn_xy: Dict[str, int], entry: Dict[str, Any]) -> Unit:
    # --- Roster fields (with safe defaults) ---
    name = str(entry.get("name") or entry.get("class") or "Unit")
    class_name = str(entry.get("class") or "Class")
    sprite = entry.get("sprite")
    fx = entry.get("fx")

    inv = list(entry.get("inventory") or [])
    spells = list(entry.get("spells") or [])

    # Enforce 4-item inventory limit
    from .models import MAX_INVENTORY_SIZE
    if len(inv) > MAX_INVENTORY_SIZE:
        print(f"Warning: {name} has {len(inv)} items, truncating to {MAX_INVENTORY_SIZE}")
        inv = inv[:MAX_INVENTORY_SIZE]

    # Hierarchical spell system
    spell_families = dict(entry.get("spell_families") or {})
    spell_learns_data = entry.get("spell_learns", {})
    # Convert string keys to int keys for spell_learns
    spell_learns = {}
    for level_str, learns in spell_learns_data.items():
        spell_learns[int(level_str)] = learns

    stats = dict(entry.get("stats") or {})
    growth = dict(entry.get("growth") or {})

    move_modes_raw = entry.get("move_modes") or ["ground"]
    move_modes = set(move_modes_raw) if isinstance(move_modes_raw, (list, set, tuple)) else {"ground"}

    start_level = int(entry.get("start_level", 1) or 1)
    start_level = max(1, start_level)

    # --- Stats: roster.stats overrides engine defaults ---
    merged = {**ENGINE_DEFAULTS, **stats}

    # Spawn coords
    x = int(spawn_xy["x"])
    y = int(spawn_xy["y"])

    # --- Create the unit at "join template" baseline (Level 1) ---
    u = Unit(
        id=uid,
        team=team,
        name=name,
        class_name=class_name,
        sprite=sprite,
        equipped_weapon=None,  # Will be set below via auto-equip
        inventory=inv,
        spells=spells,
        spell_families=spell_families,
        spell_learns=spell_learns,
        x=x,
        y=y,
        agility=int(merged["agility"]),
        move=int(merged["move"]),
        attack=int(merged["attack"]),
        defense=int(merged["defense"]),
        max_hp=int(merged["max_hp"]),
        max_mp=int(merged["max_mp"]),
        move_modes=move_modes,
        fx=fx,
        level=1,          # important: we "build up" to start_level
        exp=0,            # join with 0 exp at that level (v1)
        growth=growth,
    )

    # Fill pools
    u.hp, u.mp = u.max_hp, u.max_mp

    # --- Apply start_level growth BEFORE equipment bonuses ---
    # This keeps "base stats" = stats after leveling, and weapon bonuses on top.
    if start_level > 1:
        # If you implemented apply_start_level() elsewhere, call it here.
        # Example:
        #   apply_start_level(u, start_level, seed=uid)
        #
        # Minimal fallback (if apply_start_level not added yet):
        u.level = start_level

    # --- Save base stats (post-leveling, pre-weapon) ---
    u.base_attack = u.attack
    u.base_defense = u.defense
    u.base_agility = u.agility
    u.base_move = u.move

    # --- Auto-equip first weapon in inventory (if any and valid for class) ---
    from .equipment import can_equip_weapon, equip_weapon
    from .items import get_item_profile

    for item_key in inv:
        prof = get_item_profile(item_key)
        if prof.get("type") == "weapon":
            can_equip, reason = can_equip_weapon(u, item_key)
            if can_equip:
                equip_weapon(u, item_key)
                break  # Only equip first valid weapon
            else:
                print(f"Warning: {name} cannot equip {item_key}: {reason}")

    return u

def _take_roster_entry(roster_list: List[Dict[str, Any]], unit_name: str) -> Optional[Dict[str, Any]]:
    """
    Finds and removes the first roster entry whose name matches unit_name (case-insensitive).
    Returns the entry or None.
    """
    target = unit_name.strip().lower()
    for i, entry in enumerate(roster_list):
        name = str(entry.get("name", "")).strip().lower()
        if name == target:
            return roster_list.pop(i)
    return None

def _find_roster_template(roster: List[Dict[str, Any]], unit_name: str) -> Optional[Dict[str, Any]]:
    target = unit_name.strip().lower()
    for entry in roster:
        name = str(entry.get("name", "")).strip().lower()
        if name == target:
            return entry
    return None

def start_battle(map_name: str = "map01.json", blue_override_units: Optional[List[Unit]] = None) -> GameState:
    data = load_map_json(map_name)
    grid = Grid(w=data["w"], h=data["h"], tiles=data["tiles"])
    roster = load_roster()
    roster_all = list(roster)  # keep templates available even if we pop from pools


    blue_spawns = list(data["spawns"]["blue"])
    red_spawns  = list(data["spawns"]["red"])

    # Working pools of roster entries per team
    blue_chars = [r for r in roster if r.get("team") == "blue"]
    red_chars  = [r for r in roster if r.get("team") == "red"]

    # Fallback: if roster is missing a side, manufacture a basic row
    if not blue_chars: blue_chars = [{"team":"blue","class":"Warrior","name":"Warrior"}]
    if not red_chars:  red_chars  = [{"team":"red","class":"Warrior","name":"Warrior"}]

    units: List[Unit] = []
    uid = 1
    def next_uid() -> str:
       nonlocal uid
       out = f"u{uid:04d}"
       uid += 1
       return out

    used_positions: set[tuple[int, int]] = set()

    # ---- explicit placements ----
    blue_formation_slots: list[dict[str, int]] = []
    # ---- explicit placements ----
    placements = data.get("placements") or []
    for p in placements:
        unit_name = str(p.get("unit", "")).strip()
        team = str(p.get("team", "")).strip() or "blue"
        x = int(p.get("x"))
        y = int(p.get("y"))

        if not grid.in_bounds(x, y):
            raise ValueError(f"Placement out of bounds {x},{y}: {p}")
        if (x, y) in used_positions:
            raise ValueError(f"Duplicate placement position {x},{y}: {p}")

        # ✅ NEW: If we have a persisted blue force, treat blue placements as formation slots ONLY.
        if blue_override_units and team == "blue":
            blue_formation_slots.append({"x": x, "y": y})
            used_positions.add((x, y))
            blue_spawns = [s for s in blue_spawns if (int(s["x"]), int(s["y"])) != (x, y)]
            continue

        # --- existing behavior for red (and blue when no override) ---
        if not unit_name:
            raise ValueError(f"Invalid placement (missing unit): {p}")

        if team == "blue":
            entry = _take_roster_entry(blue_chars, unit_name) or _take_roster_entry(red_chars, unit_name)
        else:
            entry = _take_roster_entry(red_chars, unit_name) or _take_roster_entry(blue_chars, unit_name)

        if entry is None:
            template = _find_roster_template(roster_all, unit_name)
            if template is None:
                available = sorted({str(r.get("name", "")).strip() for r in roster_all if r.get("name")})
                raise ValueError(
                    f"Unknown unit in placements: {unit_name}. "
                    f"Available names include: {available[:20]}"
                )
            entry = dict(template)

        units.append(_unit_from_roster(next_uid(), team, {"x": x, "y": y}, entry))
        used_positions.add((x, y))

        if team == "blue":
            blue_spawns = [s for s in blue_spawns if (int(s["x"]), int(s["y"])) != (x, y)]
        elif team == "red":
            red_spawns = [s for s in red_spawns if (int(s["x"]), int(s["y"])) != (x, y)]


 # Blue side: use override roster first (if provided), else templates
    if blue_override_units:
        placed_override = 0

        # Preferred spawn slots: formation placements first, then normal blue spawns
        preferred_slots = blue_formation_slots + blue_spawns

        for i, xy in enumerate(preferred_slots):
            if i >= len(blue_override_units):
                break

            u = blue_override_units[i]
            u.id = next_uid()
            u.team = "blue"
            u.x, u.y = int(xy["x"]), int(xy["y"])
            u.alive = True

            used_positions.add((u.x, u.y))
            units.append(u)
            placed_override += 1

        # Remove any remaining blue_spawns that were consumed by placing into spawns list
        # (Formation slots were already removed earlier)
        # placed_into_spawns = max(0, placed_override - len(blue_formation_slots))
        placed_into_spawns = max(0, placed_override - len(blue_formation_slots))
        blue_spawns = blue_spawns[placed_into_spawns:]


    # Any remaining blue spawns get filled from template roster
    # (but ONLY if we're not using blue_override_units - i.e., fresh battle from menu)
    if blue_override_units is None:
        for xy in blue_spawns:
            x, y = int(xy["x"]), int(xy["y"])
            if (x, y) in used_positions:
                continue
            entry = blue_chars.pop(0) if blue_chars else roster_all[0]
            u = _unit_from_roster(next_uid(), "blue", {"x": x, "y": y}, entry)
            used_positions.add((x, y))
            units.append(u)

    # Red spawns (unchanged template fill)
    for xy in red_spawns:
        x, y = int(xy["x"]), int(xy["y"])
        if (x, y) in used_positions:
            continue
        entry = red_chars.pop(0) if red_chars else roster_all[0]
        u = _unit_from_roster(next_uid(), "red", {"x": x, "y": y}, entry)
        used_positions.add((x, y))
        units.append(u)


    gs = GameState(grid=grid, units=units)
    gs.init_round_queue()
    gs.advance_turn()
    return gs
