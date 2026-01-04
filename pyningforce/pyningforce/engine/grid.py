from dataclasses import dataclass
from typing import List, Tuple, Dict, Set

Coord = Tuple[int, int]

# Terrain dictionary
# - allowed_modes: which unit movement modes may ENTER/LAND on this tile
# - cost: per-mode move cost (A* will use this later). If a mode isn't listed, treat as very high / disallowed.
# - color: just for rendering right now
TERRAIN: Dict[str, dict] = {
    # Plain: ground + air can land; water units cannot (they're "in water")
    "P": {"name": "Plain",   "allowed_modes": {"ground", "air"},        "cost": {"ground": 1, "air": 1}, "color": (70,110,70)},
    # Forest: harder for ground, easy for air
    "F": {"name": "Forest",  "allowed_modes": {"ground", "air"},        "cost": {"ground": 2, "air": 1}, "color": (40,80,40)},
    # Wall/Cliff: only air may land (if you prefer “air can FLY OVER but not LAND”, set allowed_modes={"__none__"})
    "W": {"name": "Wall",    "allowed_modes": {"air"},                  "cost": {"air": 1},              "color": (90,90,90)},
    # Shallow water: ground can wade (slow), water & air fine
    "S": {"name": "Shallow", "allowed_modes": {"ground", "water", "air"},"cost": {"ground": 2, "water":1, "air":1}, "color": (60,100,140)},
    # Deep water: only water & air
    "D": {"name": "Deep",    "allowed_modes": {"water", "air"},         "cost": {"water": 1, "air": 1}, "color": (40,80,120)},
    # Ice: only water & air
    "I": {"name": "Ice",     "allowed_modes": {"ground", "air"},         "cost": {"ground": 2,"water": 1, "air": 1}, "color": (100,180,220)},
    # Mountain: only air
    "M": {"name": "Mountain", "allowed_modes": {"air"},                  "cost": {"air": 1},              "color": (120,120,120)},
    # None/void: nobody can land
    "X": {"name": "Void",    "allowed_modes": set(),                    "cost": {},                      "color": (20,20,20)},
}

@dataclass
class Grid:
    w: int
    h: int
    tiles: List[List[str]]  # rows of terrain codes

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.w and 0 <= y < self.h

    def terrain_info(self, x: int, y: int) -> dict:
        code = self.tiles[y][x]

        # Allow tile variants like "P2", "F3", "S_mossy" etc.
        # Base terrain is always the first character.
        base = str(code)[0] if code else "P"

        return TERRAIN.get(base, TERRAIN["P"])


    # ✅ Future-proof passability: any shared mode between unit and tile means it's enterable
    def can_enter(self, unit_modes: Set[str], x: int, y: int) -> bool:
        info = self.terrain_info(x, y)
        allowed = info["allowed_modes"]
        return len(unit_modes & allowed) > 0

    # ✅ For A*: cheapest cost among the unit's modes that are allowed on this tile
    def step_cost(self, unit_modes: Set[str], x: int, y: int) -> int:
        info = self.terrain_info(x, y)
        allowed = unit_modes & info["allowed_modes"]
        if not allowed:
            return 10**9  # effectively impassable
        costs = info.get("cost", {})
        # default to 1 if a mode is allowed but unlisted in cost (convenience)
        return min(costs.get(mode, 1) for mode in allowed)

    def neighbors4(self, x: int, y: int):
        for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
            nx, ny = x+dx, y+dy
            if self.in_bounds(nx, ny):
                yield nx, ny
