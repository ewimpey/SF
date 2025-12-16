import random
import json
from collections import deque
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict, Any
from importlib.resources import files

from .models import Unit
from .grid import Grid
from ..dataio.loader import load_map_json
from .weapons import get_weapon_profile, get_bonus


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
    current_unit_id: Optional[int] = None
    last_round_last_unit_id: Optional[int] = None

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

    inspected_unit_id: Optional[int] = None

    # menu & target
    menu_index: int = 0
    item_key: Optional[str] = None

    spell_key: Optional[str] = None
    spell_index: int = 0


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
    def unit_by_id(self, uid: int) -> Optional[Unit]:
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
            self.message = "Red wins! (R to restart)"
        elif not self.team_units("red"):
            self.winner = "blue"
            self.message = "Blue wins! (R to restart)"

def load_roster() -> List[Dict[str, Any]]:
    p = files("pyningforce.content").joinpath("roster.json")
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("roster.json must be a JSON array")
    return data

def _unit_from_roster(uid: int, team: str, spawn_xy: Dict[str,int], entry: Dict[str,Any]) -> Unit:
    # Extract fields with fallbacks
    name = entry.get("name", entry.get("class", "Unit"))
    class_name = entry.get("class", "Class")
    sprite = entry.get("sprite")
    weapon = entry.get("weapon")
    inv = entry.get("inventory", [])
    spells = entry.get("spells", []) or []
    fx = entry.get("fx")
    stats = entry.get("stats", {})
    growth = entry.get("growth", {})
    move_modes = set(entry.get("move_modes", [])) if entry.get("move_modes") else {"ground"}

    # Compose stat block (roster.stats overrides engine defaults)
    merged = {**ENGINE_DEFAULTS, **stats}

    u = Unit(
        id=uid, team=team,
        name=name, class_name=class_name, sprite=sprite,
        weapon=weapon,
        inventory=list(inv),
        spells=list(spells),
        x=spawn_xy["x"], y=spawn_xy["y"],
        agility=merged["agility"],
        move=merged["move"],
        attack=merged["attack"],
        defense=merged["defense"],
        max_hp=merged["max_hp"],
        max_mp=merged["max_mp"],
        move_modes=move_modes,
        fx=fx,
        level=merged["level"], exp=merged["exp"],
        growth=growth
    )
    u.hp, u.mp = u.max_hp, u.max_mp

    # Save base stats before equipment modifies them
    u.base_attack = u.attack
    u.base_defense = u.defense
    u.base_agility = u.agility
    u.base_move = u.move

    # Apply weapon bonuses (v1: add on top of base)
    prof = get_weapon_profile(u.weapon)
    u.attack = u.base_attack + get_bonus(prof, "attack")
    u.defense = u.base_defense + get_bonus(prof, "defense")
    u.agility = u.base_agility + get_bonus(prof, "agility")
    u.move = u.base_move + get_bonus(prof, "move")
    return u

def start_battle(map_name: str = "map01.json") -> GameState:
    data = load_map_json(map_name)
    grid = Grid(w=data["w"], h=data["h"], tiles=data["tiles"])
    roster = load_roster()

    blue_spawns = data["spawns"]["blue"]
    red_spawns  = data["spawns"]["red"]
    blue_chars  = [r for r in roster if r.get("team") == "blue"]
    red_chars   = [r for r in roster if r.get("team") == "red"]

    # Fallback: if roster is missing a side, manufacture a basic row
    if not blue_chars: blue_chars = [{"team":"blue","class":"Warrior","name":"Warrior"}]
    if not red_chars:  red_chars  = [{"team":"red","class":"Warrior","name":"Warrior"}]

    units: List[Unit] = []
    uid = 1

    # Pair spawns with roster entries (cycle if fewer characters than spawns)
    for i, xy in enumerate(blue_spawns):
        entry = blue_chars[i % len(blue_chars)]
        units.append(_unit_from_roster(uid, "blue", xy, entry)); uid += 1

    for i, xy in enumerate(red_spawns):
        entry = red_chars[i % len(red_chars)]
        units.append(_unit_from_roster(uid, "red", xy, entry)); uid += 1

    gs = GameState(grid=grid, units=units)
    gs.init_round_queue()
    gs.advance_turn()
    return gs
    