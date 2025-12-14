from typing import List, Tuple
from .state import GameState
from .pathfinding import reachable_tiles, a_star

def manhattan(a: Tuple[int,int], b: Tuple[int,int]) -> int:
    return abs(a[0]-b[0]) + abs(a[1]-b[1])

def compute_move_range(gs: GameState, unit) -> List[Tuple[int,int]]:
    """
    Return all tiles the unit can move to, excluding occupied by enemies.
    Uses Dijkstra float costs.
    """
    occ = {(u.x, u.y) for u in gs.living() if u.id != unit.id and u.team != unit.team}
    reach = reachable_tiles(gs.grid, unit, unit.pos())
    tiles = [pos for pos, cost in reach.items() if pos not in occ]
    return tiles

def compute_attack_range(gs: GameState, unit) -> List[Tuple[int,int]]:
    tiles = []
    for nx, ny in gs.grid.neighbors4(unit.x, unit.y):
        u = gs.unit_at(nx, ny)
        if u and u.team != unit.team and u.alive:
            tiles.append((nx, ny))
    return tiles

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


def open_menu(gs: GameState):
    gs.phase = "menu"
    gs.menu_index = 0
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
        targets = compute_attack_range(gs, su)
        if not targets:
            gs.message = "No enemy in range."
        else:
            gs.phase = "target_select"
            gs.target_positions = targets
            gs.target_index = 0
            gs.message = "Select target (←/→), Enter to attack. ESC to cancel."
    else:
        gs.message = f"{choice} not implemented."

def cancel_to_menu(gs: GameState):
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def perform_attack(gs: GameState):
    su = gs.current_unit()
    if not su or not gs.target_positions: return
    tx, ty = gs.target_positions[gs.target_index]
    tgt = gs.unit_at(tx, ty)
    if not tgt:
        gs.log("Target invalid.")
        cancel_to_menu(gs); return

    gs.log(f"{su.name} attacks {tgt.name}!")

    # Deterministic MVP damage
    base = su.attack - tgt.defense
    dmg = max(1, base)

    tgt.hp -= dmg
    gs.log(f"{tgt.name} takes {dmg} damage.")
    if tgt.hp <= 0:
        tgt.alive = False
        gs.log(f"{tgt.name} is defeated!")

    end_unit_action(gs)


def end_unit_action(gs: GameState):
    if gs.winner: return
    gs.move_targets = []
    gs.attack_targets = []
    gs.preview_pos = None
    gs.phase = "move_select"
    gs.check_win()
    if not gs.winner:
        gs.advance_turn()
