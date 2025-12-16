# engine/models.py
from dataclasses import dataclass, field
from typing import Tuple, Set, Dict

@dataclass
class Unit:
    id: int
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

    spells: list[str] = field(default_factory=list)


    sprite: str | None = None

    weapon: str | None = None

    fx: str | None = None 

    alive: bool = True
    def pos(self) -> Tuple[int,int]: return (self.x, self.y)
