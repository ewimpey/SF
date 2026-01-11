# engine/models.py
from dataclasses import dataclass, field
from typing import Tuple, Set, Dict, Any, List
import hashlib
import random

# Inventory limit
MAX_INVENTORY_SIZE = 4

@dataclass
class Unit:
    id: str
    team: str
    name: str = "Unit"
    class_name: str = "Class"
    x: int = 0
    y: int = 0
    agility: int = 5
    move: int = 4
    attack: int = 7
    defense: int = 2
    max_hp: int = 20
    hp: int = 20
    max_mp: int = 0
    mp: int = 0
    move_modes: Set[str] = field(default_factory=lambda: {"ground"})
    level: int = 1
    exp: int = 0
    growth: Dict[str, float] = field(default_factory=dict)

    inventory: list[str] = field(default_factory=list)
    spells: list[str] = field(default_factory=list)  # Legacy: backward compatibility

    # Hierarchical spell system
    spell_families: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    spell_learns: Dict[int, list[Dict[str, Any]]] = field(default_factory=dict)

    sprite: str | None = None
    equipped_weapon: str | None = None  # Item key of equipped weapon
    fx: str | None = None

    alive: bool = True

    # Temporary stat modifiers (buff/debuff system)
    stat_modifiers: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    # Structure: {
    #   "attack": [{"amount": 3, "turns_left": 2, "source": "boost"}],
    #   "defense": [{"amount": -2, "turns_left": 1, "source": "slow"}]
    # }

    # Active status effects
    status_effects: List[Dict[str, Any]] = field(default_factory=list)
    # Structure: [
    #   {"type": "poison", "damage": 2, "turns_left": 5},
    #   {"type": "sleep", "turns_left": 2}
    # ]

    def pos(self) -> Tuple[int,int]:
        return (self.x, self.y)

    def get_effective_stat(self, stat: str) -> int:
        """Get stat value including temporary modifiers."""
        base = getattr(self, stat, 0)
        if stat not in self.stat_modifiers:
            return base
        total_modifier = sum(mod["amount"] for mod in self.stat_modifiers[stat])
        return max(0, base + total_modifier)

    def has_status(self, status_type: str) -> bool:
        """Check if unit has a specific status effect."""
        return any(s["type"] == status_type for s in self.status_effects)

    def is_incapacitated(self) -> bool:
        """Check if unit cannot act (sleep/stun)."""
        return self.has_status("sleep") or self.has_status("stun")

    def can_cast_spells(self) -> bool:
        """Check if unit can cast spells (not dispelled)."""
        return not self.has_status("dispel")

    # ---- EXP / LEVELING (v1) ----

    def exp_to_next(self) -> int:
        # SF-style: 100 EXP per level. Keep simple for Chapter 0.
        return 100

    def _rng_for_level(self, new_level: int) -> random.Random:
        """
        Deterministic RNG per unit + per resulting level.
        This makes growth stable across restarts (great for debugging + kids).
        """
        s = f"{self.name}|{self.id}|lvl{new_level}"
        seed = int.from_bytes(hashlib.md5(s.encode("utf-8")).digest()[:8], "big")
        return random.Random(seed)

    def _apply_growth_for_level(self, new_level: int) -> dict[str, int]:
        """
        Roll stat increases based on self.growth probabilities.
        growth keys supported now: hp, mp, attack, defense, agility, move
        """
        rng = self._rng_for_level(new_level)
        gains: dict[str, int] = {}

        def roll(key: str) -> bool:
            p = float(self.growth.get(key, 0.0) or 0.0)
            return rng.random() < p

        if roll("hp"):
            self.max_hp += 1
            # No auto-heal on level-up - stay wounded
            gains["max_hp"] = gains.get("max_hp", 0) + 1

        if roll("mp"):
            self.max_mp += 1
            # No auto-heal on level-up - stay low on MP
            gains["max_mp"] = gains.get("max_mp", 0) + 1

        if roll("attack"):
            self.attack += 1
            gains["attack"] = gains.get("attack", 0) + 1

        if roll("defense"):
            self.defense += 1
            gains["defense"] = gains.get("defense", 0) + 1

        if roll("agility"):
            self.agility += 1
            gains["agility"] = gains.get("agility", 0) + 1

        if roll("move"):
            self.move += 1
            gains["move"] = gains.get("move", 0) + 1

        return gains

    def level_up(self) -> dict[str, int]:
        self.level += 1
        return self._apply_growth_for_level(self.level)

    def gain_exp(self, amount: int) -> list[dict]:
        """
        Adds EXP; returns a list of “events” for messaging/UI later.
        Example events:
          {"type":"exp","amount":10,"exp":34}
          {"type":"level","level":2,"gains":{"attack":1}}
        """
        events: list[dict] = []
        if amount <= 0:
            return events

        self.exp += int(amount)
        events.append({"type": "exp", "amount": int(amount), "exp": self.exp})

        while self.exp >= self.exp_to_next():
            self.exp -= self.exp_to_next()
            gains = self.level_up()
            events.append({"type": "level", "level": self.level, "gains": gains, "exp": self.exp})

        return events

    def apply_start_level(self, start_level: int):
        """
        Used when creating a Unit from roster data.
        Applies deterministic level-ups so a L4 recruit is “naturally grown” from the base.
        """
        start_level = max(1, int(start_level or 1))
        self.level = 1
        self.exp = 0
        # bring HP/MP up to max (safe)
        self.hp = self.max_hp
        self.mp = self.max_mp

        for _ in range(1, start_level):
            self.level_up()
