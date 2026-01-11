from typing import List, Tuple, Optional
from .state import GameState
from .pathfinding import reachable_tiles, a_star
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
    # Use equipped weapon from unified item system
    weapon_key = getattr(unit, "equipped_weapon", None)
    prof = get_item_profile(weapon_key) if weapon_key else {}
    allowed = set(prof.get("dists", [1]))  # Default to melee range 1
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
    # Use equipped weapon from unified item system
    weapon_key = getattr(unit, "equipped_weapon", None)
    prof = get_item_profile(weapon_key) if weapon_key else {}
    allowed = set(prof.get("dists", [1]))  # Default to melee range 1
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
    # Use equipped weapon from unified item system
    weapon_key = getattr(unit, "equipped_weapon", None)
    prof = get_item_profile(weapon_key) if weapon_key else {}
    allowed = set(prof.get("dists", [1]))  # Default to melee range 1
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

def compute_spell_targets(gs: GameState, spell_family: str, spell_level: int = 1):
    """Get valid targets for a spell based on range and target type."""
    from .magic import get_spell_level_profile

    caster = gs.current_unit()
    if not caster:
        return []

    prof = get_spell_level_profile(spell_family, spell_level)
    target_rule = prof.get("target", "enemy")
    rng = int(prof.get("range", 1) or 1)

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

def compute_spell_area(gs: GameState, spell_family: str, spell_level: int = 1) -> list[tuple[int,int]]:
    """
    Return all tiles in spell range (Manhattan diamond), regardless of occupancy.
    Used for range highlighting (like attack_area).
    """
    from .magic import get_spell_level_profile

    caster = gs.current_unit()
    if not caster:
        return []

    prof = get_spell_level_profile(spell_family, spell_level)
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


def get_aoe_pattern(pattern_type: str, center: tuple[int, int]) -> list[tuple[int, int]]:
    """
    Generate AoE tile patterns.

    Patterns:
    - "single": Just the center tile
    - "plus": Center + 4 adjacent tiles (5 total)
    - "diamond": Center + Manhattan distance ≤ 2 (13 total)
    """
    cx, cy = center

    if pattern_type == "single":
        return [(cx, cy)]

    elif pattern_type == "plus":
        return [
            (cx, cy),           # center
            (cx-1, cy),         # left
            (cx+1, cy),         # right
            (cx, cy-1),         # up
            (cx, cy+1)          # down
        ]

    elif pattern_type == "diamond":
        tiles = []
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                if abs(dx) + abs(dy) <= 2:
                    tiles.append((cx + dx, cy + dy))
        return tiles

    return [(cx, cy)]  # fallback


def get_aoe_targets(gs: GameState, pattern_type: str, center_unit_pos: tuple[int, int], target_team: str) -> list:
    """
    Get all units affected by AoE pattern.

    Args:
        gs: Game state
        pattern_type: "single", "plus", or "diamond"
        center_unit_pos: Position of the targeted unit (pattern center)
        target_team: "ally" or "enemy" filter

    Returns:
        List of Unit objects within the AoE pattern
    """
    pattern_tiles = get_aoe_pattern(pattern_type, center_unit_pos)
    affected_units = []

    for tile in pattern_tiles:
        unit = gs.unit_at(tile[0], tile[1])
        if not unit:
            continue

        # Filter by target type
        caster = gs.current_unit()
        if not caster:
            continue

        if target_team == "ally" and unit.team == caster.team:
            affected_units.append(unit)
        elif target_team == "enemy" and unit.team != caster.team:
            affected_units.append(unit)

    return affected_units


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
    AI planning for enemy units. Returns dict with action type and details.
    Returns: {"action": "attack"|"spell"|"move", ...details...}
    """
    from .magic import get_available_families, get_unlocked_levels, get_spell_level_profile
    # Use local manhattan function (defined at line 12)

    su = gs.current_unit()
    if not su or gs.winner or su.team != "red":
        return {"action": "none"}

    # === PHASE 1: Check for healing needs ===
    families = get_available_families(su)

    # Check if unit can heal
    if "heal" in families:
        levels = get_unlocked_levels(su, "heal")
        if levels:
            level = max(levels)
            prof = get_spell_level_profile("heal", level)
            mp_cost = prof.get("mp_cost", 0)
            spell_range = int(prof.get("range", 1) or 1)

            if su.mp >= mp_cost:
                # Build list of all allies who need healing (including self)
                allies = gs.team_units(su.team)
                heal_candidates = []

                for ally in allies:
                    hp_missing = ally.max_hp - ally.hp
                    if hp_missing <= 0:
                        continue  # Full HP, skip

                    # Check if in range
                    if manhattan((su.x, su.y), (ally.x, ally.y)) > spell_range:
                        continue

                    # Calculate damage threshold: at least 50% HP lost OR at least 15 HP lost (whichever is less)
                    threshold = min(ally.max_hp * 0.5, 15)

                    if hp_missing >= threshold:
                        # Priority score: higher level = higher priority, more HP missing = higher priority
                        priority = ally.level * 10 + hp_missing
                        heal_candidates.append({
                            "unit": ally,
                            "priority": priority,
                            "hp_missing": hp_missing
                        })

                # Sort by priority (highest first)
                if heal_candidates:
                    heal_candidates.sort(key=lambda c: c["priority"], reverse=True)
                    best_target = heal_candidates[0]["unit"]

                    return {
                        "action": "spell",
                        "spell_family": "heal",
                        "spell_level": level,
                        "target_id": best_target.id,
                        "move_to": None
                    }

    # === PHASE 2: Check for damage spells (with movement) ===
    damage_families = [f for f in families if f in ["blaze", "freeze"]]

    if damage_families:
        enemies = gs.team_units("blue")  # AI is red team

        # Calculate reachable positions for potential spell casting
        blocked = {(u.x, u.y) for u in gs.living() if u.id != su.id}
        reach = reachable_tiles_blocked(gs.grid, su, su.pos(), blocked)
        occupied = {(u.x, u.y) for u in gs.living() if u.id != su.id}
        candidates = [pos for pos in reach.keys() if pos not in occupied]
        if su.pos() not in candidates:
            candidates.append(su.pos())

        for family in damage_families:
            levels = get_unlocked_levels(su, family)
            if not levels:
                continue

            # Use highest level we can afford
            for level in sorted(levels, reverse=True):
                prof = get_spell_level_profile(family, level)
                mp_cost = prof.get("mp_cost", 0)
                spell_range = int(prof.get("range", 1) or 1)

                # Debug logging
                print(f"[AI DEBUG] {su.name} @ ({su.x},{su.y}) considering {family} L{level}")
                print(f"  MP: {su.mp}/{su.max_mp}, Cost: {mp_cost}, Range: {spell_range}")

                if su.mp < mp_cost:
                    print(f"  SKIP: Insufficient MP")
                    continue

                # Find best position to cast spell from
                best_spell_plan = None
                best_target_hp = float('inf')

                for (px, py) in candidates:
                    # Find enemies in range from this position
                    targets_from_here = [
                        e for e in enemies
                        if manhattan((px, py), (e.x, e.y)) <= spell_range
                    ]

                    if targets_from_here:
                        # Pick lowest HP target from this position
                        target = min(targets_from_here, key=lambda e: e.hp)

                        # Prefer positions where we can target lowest HP enemy
                        if target.hp < best_target_hp:
                            best_target_hp = target.hp
                            best_spell_plan = {
                                "move_to": (px, py) if (px, py) != su.pos() else None,
                                "target": target,
                                "num_targets": len(targets_from_here)
                            }

                if best_spell_plan:
                    target = best_spell_plan["target"]
                    move_pos = best_spell_plan["move_to"]

                    print(f"  FOUND SPELL TARGET: {target.name} @ ({target.x},{target.y}), HP={target.hp}")
                    if move_pos:
                        dist_to_move = manhattan((su.x, su.y), move_pos)
                        print(f"  Will move to {move_pos} (distance: {dist_to_move}, move range: {su.move}) to cast")
                        print(f"  Target distance from cast position: {manhattan(move_pos, (target.x, target.y))}")
                    else:
                        print(f"  Casting from current position")
                        print(f"  Target distance: {manhattan((su.x, su.y), (target.x, target.y))}")

                    return {
                        "action": "spell",
                        "spell_family": family,
                        "spell_level": level,
                        "target_id": target.id,
                        "move_to": move_pos
                    }
                else:
                    print(f"  No positions found to cast {family} L{level}")

    # === PHASE 3: Fallback to melee attack ===
    blocked = {(u.x, u.y) for u in gs.living() if u.id != su.id}
    reach = reachable_tiles_blocked(gs.grid, su, su.pos(), blocked)

    occupied = {(u.x, u.y) for u in gs.living() if u.id != su.id}
    candidates = [pos for pos in reach.keys() if pos not in occupied]
    if su.pos() not in candidates:
        candidates.append(su.pos())

    enemies = [u for u in gs.living() if u.team != su.team]
    if not enemies:
        return {"action": "none"}

    def dist_to_nearest_enemy(px: int, py: int) -> int:
        return min(abs(px - e.x) + abs(py - e.y) for e in enemies)

    # Prefer tiles that can attack this turn
    for (x, y) in sorted(candidates):
        targets = _attack_targets_from_pos(gs, su, x, y)
        if targets:
            return {"action": "attack", "move_to": (x, y), "targets": targets}

    # Otherwise, move toward nearest enemy
    best = min(candidates, key=lambda p: (dist_to_nearest_enemy(p[0], p[1]), p[1], p[0]))
    targets = _attack_targets_from_pos(gs, su, best[0], best[1])
    return {"action": "move", "move_to": best, "targets": targets}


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

        # Show item action menu (Use/Equip/Give/Drop)
        gs.phase = "item_action_select"
        gs.item_action_index = 0
        gs.message = "What to do? (↑/↓), Enter to select, ESC to go back."
        return

    elif choice == "Magic":
        # Check if unit is dispelled
        if not su.can_cast_spells():
            gs.message = f"{su.name} is dispelled and cannot cast!"
            return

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


def item_action_confirm(gs: GameState):
    """Handle selection of Use/Equip/Give/Drop action"""
    su = gs.current_unit()
    if not su:
        return

    actions = ["Use", "Equip", "Give", "Drop"]
    action = actions[gs.item_action_index % len(actions)]

    if action == "Use":
        # Show item list for use
        inv = getattr(su, "inventory", []) or []
        if not inv:
            gs.message = "No items."
            gs.phase = "menu"
            return

        gs.phase = "item_select"
        gs.item_index = 0
        gs.item_key = None
        gs.message = "Use which item? (↑/↓), Enter to select, ESC to go back."

    elif action == "Equip":
        # Show weapon selection menu
        from .items import get_item_profile
        inv = getattr(su, "inventory", []) or []
        weapons = []
        for item_key in inv:
            prof = get_item_profile(item_key)
            if prof.get("type") == "weapon":
                weapons.append(item_key)

        if not weapons:
            gs.message = f"{su.name} has no weapons to equip."
            gs.phase = "menu"
            return

        gs.phase = "equip_weapon_select"
        gs.item_index = 0
        gs.equip_weapon_options = weapons + ["None"]
        gs.message = "Equip which weapon? (↑/↓), Enter to select, ESC to go back."

    elif action == "Give":
        # Show item list for giving
        inv = getattr(su, "inventory", []) or []
        if not inv:
            gs.message = "No items."
            gs.phase = "menu"
            return

        gs.phase = "item_select_give"
        gs.item_index = 0
        gs.item_key = None
        gs.message = "Give which item? (↑/↓), Enter to select, ESC to go back."

    elif action == "Drop":
        # Show item list for dropping
        inv = getattr(su, "inventory", []) or []
        if not inv:
            gs.message = "No items."
            gs.phase = "menu"
            return

        gs.phase = "item_select_drop"
        gs.item_index = 0
        gs.item_key = None
        gs.message = "Drop which item? (↑/↓), Enter to select, ESC to go back."

def cancel_to_menu(gs: GameState):
    gs.attack_area = []
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def cancel_item_action_to_menu(gs: GameState):
    """Cancel from item action select back to menu"""
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def cancel_item_to_menu(gs: GameState):
    gs.item_key = None
    gs.target_positions = []
    gs.target_index = 0
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def cancel_item_to_action(gs: GameState):
    """Cancel from item selection back to action menu"""
    gs.item_key = None
    gs.target_positions = []
    gs.target_index = 0
    gs.phase = "item_action_select"
    gs.message = "What to do? (↑/↓), Enter to select, ESC to go back."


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


def equip_weapon_confirm(gs: GameState):
    """Handle weapon equipping in battle"""
    su = gs.current_unit()
    if not su or not hasattr(gs, 'equip_weapon_options'):
        return

    selected = gs.equip_weapon_options[gs.item_index % len(gs.equip_weapon_options)]

    if selected == "None":
        # Unequip
        from .equipment import unequip_weapon
        success, msg = unequip_weapon(su)
        gs.message = msg
    else:
        # Equip weapon
        from .equipment import equip_weapon, get_stat_delta
        delta = get_stat_delta(su, selected)
        success, msg = equip_weapon(su, selected)

        # Enhanced message with stat deltas
        if success and delta:
            delta_parts = []
            for stat, change in delta.items():
                if change > 0:
                    delta_parts.append(f"{stat} +{change}")
                elif change < 0:
                    delta_parts.append(f"{stat} {change}")
            if delta_parts:
                msg += f" ({', '.join(delta_parts)})"

        gs.message = msg

    # Recalculate attack range since stats changed
    gs.attack_area = compute_attack_area(gs, su)

    # Return to menu
    gs.phase = "menu"


def item_select_give_confirm(gs: GameState):
    """Handle item selection for Give action - show adjacent allies"""
    su = gs.current_unit()
    if not su:
        return

    # Get stacks and selected item
    from collections import Counter
    inv = getattr(su, "inventory", []) or []
    stacks = list(Counter(inv).items())
    if not stacks:
        gs.message = "No items."
        gs.phase = "menu"
        return

    item_key = stacks[gs.item_index % len(stacks)][0]
    gs.item_key = item_key

    # Find adjacent allies
    adjacent_allies = []
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        nx, ny = su.x + dx, su.y + dy
        ally = gs.unit_at(nx, ny)
        if ally and ally.team == su.team and ally.uid != su.uid and ally.alive:
            adjacent_allies.append((nx, ny))

    if not adjacent_allies:
        gs.message = "No allies adjacent to give item to."
        gs.phase = "menu"
        return

    gs.phase = "give_target_select"
    gs.target_positions = adjacent_allies
    gs.target_index = 0
    from .items import get_item_name
    gs.message = f"Give {get_item_name(item_key)} to whom? Enter to confirm, ESC to cancel."


def give_item_confirm(gs: GameState):
    """Confirm giving item to selected ally"""
    su = gs.current_unit()
    if not su or not gs.target_positions or not gs.item_key:
        return

    tx, ty = gs.target_positions[gs.target_index]
    target = gs.unit_at(tx, ty)
    if not target:
        gs.message = "Target invalid."
        gs.phase = "menu"
        return

    # Check if target has room
    target_inv = getattr(target, "inventory", []) or []
    from .models import MAX_INVENTORY_SIZE
    if len(target_inv) >= MAX_INVENTORY_SIZE:
        gs.message = f"{target.name}'s inventory is full!"
        gs.phase = "menu"
        return

    # Give item
    user_inv = getattr(su, "inventory", []) or []
    if gs.item_key in user_inv:
        user_inv.remove(gs.item_key)
        target_inv.append(gs.item_key)

        # Check if we gave away equipped weapon
        if getattr(su, "equipped_weapon", None) == gs.item_key:
            from .equipment import unequip_weapon
            unequip_weapon(su)

        from .items import get_item_name
        gs.message = f"Gave {get_item_name(gs.item_key)} to {target.name}."
    else:
        gs.message = "Item not found."

    gs.item_key = None
    gs.phase = "menu"


def item_select_drop_confirm(gs: GameState):
    """Handle item selection for Drop action"""
    su = gs.current_unit()
    if not su:
        return

    # Get stacks and selected item
    from collections import Counter
    inv = getattr(su, "inventory", []) or []
    stacks = list(Counter(inv).items())
    if not stacks:
        gs.message = "No items."
        gs.phase = "menu"
        return

    item_key = stacks[gs.item_index % len(stacks)][0]

    # Drop item
    if item_key in inv:
        inv.remove(item_key)

        # Check if we dropped equipped weapon
        if getattr(su, "equipped_weapon", None) == item_key:
            from .equipment import unequip_weapon
            unequip_weapon(su)
            # Recalculate attack range since stats changed
            gs.attack_area = compute_attack_area(gs, su)

        from .items import get_item_name
        gs.message = f"Dropped {get_item_name(item_key)}."
    else:
        gs.message = "Item not found."

    gs.phase = "menu"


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

def apply_spell_effect(
    gs: GameState,
    caster_id: str,
    target_id: str,
    spell_family: str,
    spell_level: int = 1
) -> dict:
    """Apply spell effect - now supports AoE, buffs, and status."""
    from .magic import get_spell_level_profile

    caster = gs.unit_by_id(caster_id)
    target = gs.unit_by_id(target_id)
    if not caster or not target:
        return {"ok": False, "kind": "none", "amount": 0}

    prof = get_spell_level_profile(spell_family, spell_level)
    mp_cost = int(prof.get("mp_cost", 0) or 0)

    # Deduct MP
    caster.mp = max(0, caster.mp - mp_cost)

    effect = prof.get("effect", {})
    kind = effect.get("kind", "none")

    # Check for AoE pattern
    aoe_pattern = effect.get("aoe_pattern", "single")
    target_rule = prof.get("target", "enemy")
    affected_units = get_aoe_targets(gs, aoe_pattern, (target.x, target.y), target_rule)

    results = []

    for unit in affected_units:
        if kind == "heal":
            amt = int(effect.get("amount", 0) or 0)
            before = unit.hp
            unit.hp = min(unit.max_hp, unit.hp + amt)
            actual = unit.hp - before
            results.append({"unit_id": unit.id, "kind": "heal", "amount": actual})

        elif kind == "damage":
            amounts = effect.get("amounts", [])
            if amounts:
                dmg = random.choice(amounts)
                unit.hp = max(0, unit.hp - dmg)
                results.append({"unit_id": unit.id, "kind": "damage", "amount": dmg})

        elif kind == "stat_buff" or kind == "stat_debuff":
            stat = effect.get("stat", "attack")  # attack, defense, agility
            amount = int(effect.get("amount", 0) or 0)
            if kind == "stat_debuff":
                amount = -abs(amount)  # ensure negative
            duration = int(effect.get("duration", 3) or 3)

            # Add modifier to unit
            if stat not in unit.stat_modifiers:
                unit.stat_modifiers[stat] = []
            unit.stat_modifiers[stat].append({
                "amount": amount,
                "turns_left": duration,
                "source": spell_family
            })
            results.append({"unit_id": unit.id, "kind": kind, "stat": stat, "amount": amount})

        elif kind == "status_apply":
            status_type = effect.get("status", "poison")  # poison, sleep, stun, dispel
            duration = int(effect.get("duration", 3) or 3)
            damage_per_turn = int(effect.get("damage_per_turn", 0) or 0)

            # Apply status effect
            status_data = {
                "type": status_type,
                "turns_left": duration
            }
            if damage_per_turn > 0:
                status_data["damage"] = damage_per_turn

            unit.status_effects.append(status_data)
            results.append({"unit_id": unit.id, "kind": "status", "status": status_type})

        elif kind == "status_remove":
            # Detox spell - removes all status effects
            removed = len(unit.status_effects)
            unit.status_effects.clear()
            results.append({"unit_id": unit.id, "kind": "detox", "removed": removed})

    # Return summary
    return {
        "ok": True,
        "kind": kind,
        "aoe_pattern": aoe_pattern,
        "affected": results
    }


def tick_unit_effects(unit):
    """
    Process status effects and stat modifiers at start of unit's turn.
    Decrements durations and removes expired effects.
    NOTE: Poison damage now happens at END of turn via apply_poison_damage().

    Returns dict: {"expired_effects": [...]}
    """
    from .models import Unit

    result = {"expired_effects": []}

    # Process status effects - just decrement and remove expired
    effects_to_remove = []
    for i, effect in enumerate(unit.status_effects):
        # Decrement duration
        effect["turns_left"] -= 1
        if effect["turns_left"] <= 0:
            effects_to_remove.append(i)
            result["expired_effects"].append(effect["type"])

    # Remove expired effects (reverse order to preserve indices)
    for i in reversed(effects_to_remove):
        unit.status_effects.pop(i)

    # Process stat modifiers
    for stat in list(unit.stat_modifiers.keys()):
        mods_to_remove = []
        for i, mod in enumerate(unit.stat_modifiers[stat]):
            mod["turns_left"] -= 1
            if mod["turns_left"] <= 0:
                mods_to_remove.append(i)

        # Remove expired modifiers
        for i in reversed(mods_to_remove):
            unit.stat_modifiers[stat].pop(i)

        # Clean up empty stat lists
        if not unit.stat_modifiers[stat]:
            del unit.stat_modifiers[stat]

    return result


def apply_poison_damage(unit):
    """
    Apply poison damage at end of unit's turn.
    Returns dict: {"poison_damage": amount, "died": bool}
    """
    result = {"poison_damage": 0, "died": False}

    # Find poison effect
    for effect in unit.status_effects:
        if effect["type"] == "poison" and "damage" in effect:
            poison_dmg = effect["damage"]
            unit.hp = max(0, unit.hp - poison_dmg)
            result["poison_damage"] = poison_dmg

            # Check if poison killed the unit
            if unit.hp <= 0:
                unit.alive = False
                result["died"] = True

            break  # Only one poison effect at a time

    return result


def end_unit_action(gs: GameState):
    """
    End the current unit's turn.
    Now checks for poison damage and stores result in gs for battle.py to display.
    """
    if gs.winner: return

    # Check if unit has poison (but don't apply damage yet - battle.py will handle)
    su = gs.current_unit()
    poison_info = None
    if su:
        for effect in su.status_effects:
            if effect["type"] == "poison" and "damage" in effect:
                poison_info = {
                    "unit_id": su.id,
                    "unit_name": su.name,
                    "damage": effect["damage"]
                }
                break

    # If poison exists, store info and enter poison phase
    if poison_info:
        gs.pending_poison = poison_info
        gs.phase = "poison_damage"
        return  # Don't advance turn yet - battle.py will handle after showing message

    # No poison - proceed normally
    gs.move_targets = []
    gs.attack_targets = []
    gs.attack_area = []
    gs.preview_pos = None
    gs.phase = "move_select"
    gs.check_win()
    if not gs.winner:
        gs.advance_turn()
