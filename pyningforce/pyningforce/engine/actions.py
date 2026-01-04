from typing import List, Tuple, Optional
from .state import GameState
from .pathfinding import reachable_tiles, a_star
from .weapons import get_weapon_profile
from .items import get_item_profile, get_item_name
import random
from .magic import get_spell_profile, get_spell_name




def manhattan(a: Tuple[int,int], b: Tuple[int,int]) -> int:
    return abs(a[0]-b[0]) + abs(a[1]-b[1])

def compute_move_range(gs: GameState, unit) -> list[tuple[int, int]]:
    """
    Return tiles to highlight for movement.

    Rules:
    - Can't step onto enemy-occupied tiles.
    - Can traverse through allies.
    - Can't end on occupied tiles (ally/enemy) except own start tile.
    - UX: highlight friendly-occupied tiles if reachable (pass-through), but movement confirm will still block ending there.
    """
    enemy_blocked = {(u.x, u.y) for u in gs.living()
                     if u.id != unit.id and u.team != unit.team}

    # Any occupied tile (excluding self)
    occupied_any = {(u.x, u.y) for u in gs.living() if u.id != unit.id}

    # Friendlies (for pass-through highlighting)
    friendly_occ = {(u.x, u.y) for u in gs.living()
                    if u.id != unit.id and u.team == unit.team}

    reach = reachable_tiles_blocked(gs.grid, unit, unit.pos(), enemy_blocked)

    # Endable tiles: reachable and not occupied
    endable = [pos for pos in reach.keys() if pos not in occupied_any]

    # Highlight extras: reachable friendly-occupied tiles (pass-through)
    pass_through = [pos for pos in reach.keys() if pos in friendly_occ]

    tiles = list(set(endable) | set(pass_through))
    return tiles

def compute_attack_range(gs: GameState, unit) -> List[Tuple[int,int]]:
    prof = get_weapon_profile(getattr(unit, "weapon", None))
    allowed = set(prof.get("dists", [1]))
    max_d = max(allowed) if allowed else 1

    tiles: List[Tuple[int,int]] = []
    ux, uy = unit.x, unit.y

    # Manhattan diamond within max distance
    for dx in range(-max_d, max_d + 1):
        for dy in range(-max_d, max_d + 1):
            d = abs(dx) + abs(dy)
            if d == 0 or d not in allowed:
                continue
            tx, ty = ux + dx, uy + dy
            if not gs.grid.in_bounds(tx, ty):
                continue
            tgt = gs.unit_at(tx, ty)
            if tgt and tgt.alive and tgt.team != unit.team:
                tiles.append((tx, ty))

    return tiles

def compute_item_targets(gs: GameState, unit, item_key: str):
    """
    Return valid target tiles for using an item.

    Rules (v1):
    - Manhattan distance <= item.range
    - Target must be a living ally (including self)
    """
    prof = get_item_profile(item_key)
    rng = prof.get("range", 1)

    ux, uy = unit.x, unit.y
    tiles = []

    for other in gs.living():
        if other.team != unit.team:
            continue
        if manhattan((ux, uy), (other.x, other.y)) <= rng:
            tiles.append((other.x, other.y))

    # Deterministic order for cursor cycling
    tiles.sort(key=lambda p: (p[1], p[0]))
    return tiles

def compute_attack_area(gs: GameState, unit) -> List[Tuple[int,int]]:
    """
    Return all tiles in weapon attack range (Manhattan diamond), regardless of occupancy.
    """
    prof = get_weapon_profile(getattr(unit, "weapon", None))
    allowed = set(prof.get("dists", [1]))
    max_d = max(allowed) if allowed else 1

    area: List[Tuple[int,int]] = []
    ux, uy = unit.x, unit.y

    for dx in range(-max_d, max_d + 1):
        for dy in range(-max_d, max_d + 1):
            d = abs(dx) + abs(dy)
            if d == 0 or d not in allowed:
                continue
            tx, ty = ux + dx, uy + dy
            if not gs.grid.in_bounds(tx, ty):
                continue
            area.append((tx, ty))

    return area

def _attack_targets_from_pos(gs: GameState, unit, x: int, y: int):
    """Like compute_attack_range, but evaluates from an arbitrary (x,y) without mutating the unit."""
    prof = get_weapon_profile(getattr(unit, "weapon", None))
    allowed = set(prof.get("dists", [1]))
    if not allowed:
        return []
    max_d = max(allowed)

    tiles = []
    for dx in range(-max_d, max_d + 1):
        for dy in range(-max_d, max_d + 1):
            d = abs(dx) + abs(dy)
            if d == 0 or d not in allowed:
                continue
            tx, ty = x + dx, y + dy
            if not gs.grid.in_bounds(tx, ty):
                continue
            tgt = gs.unit_at(tx, ty)
            if tgt and tgt.alive and tgt.team != unit.team:
                tiles.append((tx, ty))
    return tiles

def compute_spell_targets(gs: GameState, caster, spell_key: str):
    prof = get_spell_profile(spell_key)
    rng = prof.get("range", 1)
    target_rule = prof.get("target", "enemy")  # "ally" or "enemy"

    cx, cy = caster.x, caster.y
    out = []

    for u in gs.living():
        if target_rule == "ally" and u.team != caster.team:
            continue
        if target_rule == "enemy" and u.team == caster.team:
            continue
        if manhattan((cx, cy), (u.x, u.y)) <= rng:
            out.append((u.x, u.y))

    out.sort(key=lambda p: (p[1], p[0]))
    return out

def compute_spell_area(gs: GameState, caster, spell_key: str) -> list[tuple[int,int]]:
    """
    Return all tiles in spell range (Manhattan diamond), regardless of occupancy.
    Used for range highlighting (like attack_area).
    """
    prof = get_spell_profile(spell_key)
    rng = int(prof.get("range", 1) or 1)

    cx, cy = caster.x, caster.y
    area: list[tuple[int,int]] = []

    for dx in range(-rng, rng + 1):
        for dy in range(-rng, rng + 1):
            d = abs(dx) + abs(dy)
            if d == 0 or d > rng:
                continue
            tx, ty = cx + dx, cy + dy
            if not gs.grid.in_bounds(tx, ty):
                continue
            area.append((tx, ty))

    return area


def reachable_tiles_blocked(grid, unit, start, blocked: set[tuple[int,int]]):
    """
    Like reachable_tiles(), but does not allow stepping onto blocked tiles.
    (Used for AI so it can't route through other units.)
    """
    import heapq
    from typing import Dict, List, Tuple

    frontier: List[Tuple[float, tuple[int,int]]] = []
    heapq.heappush(frontier, (0.0, start))
    costs: Dict[tuple[int,int], float] = {start: 0.0}

    while frontier:
        g, current = heapq.heappop(frontier)
        if g > unit.move:
            continue
        x, y = current
        for nx, ny in grid.neighbors4(x, y):
            if (nx, ny) in blocked:
                continue
            step_cost = grid.step_cost(unit.move_modes, nx, ny)
            if step_cost >= 1e9:
                continue
            new_cost = g + step_cost
            if new_cost <= unit.move and ((nx, ny) not in costs or new_cost < costs[(nx, ny)]):
                costs[(nx, ny)] = new_cost
                heapq.heappush(frontier, (new_cost, (nx, ny)))
    return costs


def ai_plan_turn(gs: GameState):
    """
    Return (dest_xy, target_positions) for the current unit (red).
    Does not mutate game state (except reads).
    """
    su = gs.current_unit()
    if not su or gs.winner or su.team != "red":
        return None

    blocked = {(u.x, u.y) for u in gs.living() if u.id != su.id}
    reach = reachable_tiles_blocked(gs.grid, su, su.pos(), blocked)


    occupied = {(u.x, u.y) for u in gs.living() if u.id != su.id}
    candidates = [pos for pos in reach.keys() if pos not in occupied]
    if su.pos() not in candidates:
        candidates.append(su.pos())

    enemies = [u for u in gs.living() if u.team != su.team]
    if not enemies:
        return (su.pos(), [])

    def dist_to_nearest_enemy(px: int, py: int) -> int:
        return min(abs(px - e.x) + abs(py - e.y) for e in enemies)

    # Prefer tiles that can attack this turn
    for (x, y) in sorted(candidates):
        targets = _attack_targets_from_pos(gs, su, x, y)
        if targets:
            return ((x, y), targets)

    # Otherwise, move toward nearest enemy
    best = min(candidates, key=lambda p: (dist_to_nearest_enemy(p[0], p[1]), p[1], p[0]))
    targets = _attack_targets_from_pos(gs, su, best[0], best[1])
    return (best, targets)


def do_move_or_open_menu(gs: GameState):
    su = gs.current_unit()
    if not su or gs.winner:
        return
    cx, cy = gs.cursor
    if (cx, cy) == su.pos():
        open_menu(gs)
        return
    if (cx, cy) in gs.move_targets:
        # For human players: just set position = cursor (since preview already walked them here)
        su.x, su.y = cx, cy
        gs.attack_targets = compute_attack_range(gs, su)
        open_menu(gs)
    if gs.unit_at(cx, cy) and (cx, cy) != su.pos():
        return  # occupied tile, ignore



def open_menu(gs: GameState):
    gs.phase = "menu"

    su = gs.current_unit()
    if su:
        # Refresh targets from the unit's *current* position
        gs.attack_targets = compute_attack_range(gs, su)

    # Default to Attack iff there is at least one target in range; else Stay
    gs.menu_index = 1 if (gs.attack_targets and len(gs.attack_targets) > 0) else 0

    gs.message = "Choose: Stay / Attack / Item / Magic"
    gs.preview_pos = None


def menu_confirm(gs: GameState):
    su = gs.current_unit()
    if not su: return
    choice = ["Stay","Attack","Item","Magic"][gs.menu_index]
    if choice == "Stay":
        gs.message = "Stayed."
        end_unit_action(gs)
    elif choice == "Attack":
        gs.attack_area = compute_attack_area(gs, su)
        targets = compute_attack_range(gs, su)
        if not targets:
            gs.message = "No enemy in range."
        else:
            gs.phase = "target_select"
            gs.target_positions = targets
            gs.target_index = 0
            gs.message = "Select target (←/→), Enter to attack. ESC to cancel."
    elif choice == "Item":
        inv = getattr(su, "inventory", []) or []
        if not inv:
            gs.message = "No items."
            return

        gs.phase = "item_select"
        gs.item_index = 0
        gs.item_key = None
        gs.message = "Use which item? (↑/↓), Enter to select, ESC to go back."
        return

    elif choice == "Magic":
        spells = getattr(su, "spells", []) or []
        if not spells:
            gs.message = "No spells."
            return

        gs.phase = "spell_select"
        gs.spell_index = 0
        gs.spell_key = None
        gs.message = "Cast which spell? (↑/↓), Enter to select, ESC to go back."
        return

    else:
        gs.message = f"{choice} not implemented."


def cancel_to_menu(gs: GameState):
    gs.attack_area = []
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def cancel_item_to_menu(gs: GameState):
    gs.item_key = None
    gs.target_positions = []
    gs.target_index = 0
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"


def cancel_menu_to_move(gs: GameState):
    """
    Back out of the action menu and return to move selection.

    IMPORTANT: Keep gs.move_targets so the move range stays anchored to the
    start-of-turn position (prevents infinite range via Enter -> ESC chaining).
    """
    su = gs.current_unit()
    if not su:
        return

    # Keep unit where it currently is
    gs.cursor = (su.x, su.y)
    gs.preview_pos = (su.x, su.y)

    # Back to movement selection
    gs.phase = "move_select"
    gs.menu_index = 0

    # Clear targeting/attack UI so it can refresh appropriately
    gs.target_positions = []
    gs.target_index = 0
    gs.attack_targets = []

    # NOTE: do NOT clear gs.move_targets here.
    # Leaving it intact prevents recomputing a new move range from the current tile.
    gs.message = "Move: choose a tile, Enter to confirm."

def cancel_spell_to_menu(gs: GameState):
    gs.spell_key = None
    gs.target_positions = []
    gs.target_index = 0
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"


def perform_attack(gs: GameState):
    su = gs.current_unit()
    if not su or not gs.target_positions:
        return

    tx, ty = gs.target_positions[gs.target_index]
    tgt = gs.unit_at(tx, ty)
    if not tgt:
        gs.log("Target invalid.")
        cancel_to_menu(gs)
        return

    gs.log(f"{su.name} attacks {tgt.name}!")

    base = su.attack - tgt.defense
    dmg = max(1, base)

    tgt.hp -= dmg
    gs.log(f"{tgt.name} takes {dmg} damage.")

    killed = False
    if tgt.hp <= 0:
        tgt.alive = False
        killed = True
        gs.log(f"{tgt.name} is defeated!")

    # ---- EXP (v1) ----
    # Only blue gains EXP for now (Chapter 0).
    if su.team == "blue" and tgt.team != su.team:
        xp = 10 + (20 if killed else 0)
        events = su.gain_exp(xp)

        # Minimal messaging for now (can be upgraded into the attack_anim sequence later)
        for ev in events:
            if ev["type"] == "exp":
                gs.log(f"{su.name} gains {ev['amount']} EXP. (EXP {ev['exp']})")
            elif ev["type"] == "level":
                gains = ev.get("gains", {}) or {}
                if gains:
                    gain_txt = ", ".join([f"{k}+{v}" for k, v in gains.items()])
                    gs.log(f"{su.name} reaches Level {ev['level']}! ({gain_txt})")
                else:
                    gs.log(f"{su.name} reaches Level {ev['level']}!")

    end_unit_action(gs)


def apply_item_effect(gs: GameState, user, target, item_key: str) -> int:
    """
    Apply an item's effect from user to target.
    Returns the amount applied (e.g. HP healed).
    """
    prof = get_item_profile(item_key)
    effect = prof.get("effect") or {}
    kind = effect.get("kind")

    amount_applied = 0

    if kind == "heal":
        max_amt = int(effect.get("amount", 0))
        if max_amt > 0:
            missing = max(0, target.max_hp - target.hp)
            amount_applied = min(max_amt, missing)
            target.hp += amount_applied

    # Consume one instance of the item if present
    if hasattr(user, "inventory") and item_key in user.inventory:
        user.inventory.remove(item_key)

    return amount_applied

def apply_spell_effect(gs: GameState, caster, target, spell_key: str) -> dict:
    """
    Applies the spell and spends MP.
    Returns a dict describing what happened for UI messaging.
    """
    prof = get_spell_profile(spell_key)
    mp_cost = int(prof.get("mp_cost", 0) or 0)

    if caster.mp < mp_cost:
        return {"ok": False, "reason": "Not enough MP", "mp_cost": mp_cost}

    effect = prof.get("effect") or {}
    kind = effect.get("kind", "none")

    result = {"ok": True, "kind": kind, "amount": 0, "killed": False, "mp_cost": mp_cost}

    # Spend MP up front once confirmed
    caster.mp -= mp_cost

    if kind == "heal":
        max_amt = int(effect.get("amount", 0) or 0)
        missing = max(0, target.max_hp - target.hp)
        healed = min(max_amt, missing)
        target.hp += healed
        result["amount"] = healed
        return result

    if kind == "damage":
        amounts = effect.get("amounts") or []
        dmg = random.choice(amounts) if amounts else 0
        target.hp -= dmg
        result["amount"] = dmg
        if target.hp <= 0 and target.alive:
            target.alive = False
            result["killed"] = True
        return result

    # unknown/no-op
    return result

def end_unit_action(gs: GameState):
    if gs.winner: return
    gs.move_targets = []
    gs.attack_targets = []
    gs.attack_area = []
    gs.preview_pos = None
    gs.phase = "move_select"
    gs.check_win()
    if not gs.winner:
        gs.advance_turn()
