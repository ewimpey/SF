# tactics_menu_resizable_preview.py
# - Resizable window with clean scaling (no UI clipped)
# - Live movement preview: current unit visually follows the cursor during move_select
# - Menu highlight bar for clarity
#
# Keys:
#   Arrows = move cursor
#   Enter  = action (open menu on own tile; move+menu on valid tile; confirm attack)
#   Space  = end action
#   Esc    = back from target-select
#   R      = restart

import pygame
import random
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
from collections import deque

# ----------- Base logical resolution (don't change at runtime) -----------
TILE_SIZE = 64
GRID_W, GRID_H = 10, 8
UI_H = 100
BASE_W, BASE_H = GRID_W * TILE_SIZE, GRID_H * TILE_SIZE + UI_H  # internal canvas size
FPS = 60

# ----------- Colors -----------
BLUE = (70, 160, 255)
RED = (230, 80, 80)
GREEN = (80, 200, 120)
YELLOW = (245, 215, 110)
DARK = (30, 30, 30)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
CURSOR = (255, 230, 120)
RANGE_MOVE = (90, 170, 255)
RANGE_ATK = (255, 140, 140)
MENU_BG = (35, 35, 40)
MENU_HILITE = (255, 255, 255)
MENU_SEL_BG = (70, 100, 160)  # selection highlight bar

MENU_ITEMS = ["Stay", "Attack", "Item", "Magic"]

# ----------- Helpers -----------
def manhattan(a: Tuple[int, int], b: Tuple[int, int]) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])

def in_bounds(x: int, y: int) -> bool:
    return 0 <= x < GRID_W and 0 <= y < GRID_H

def neighbors4(x: int, y: int):
    for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
        nx, ny = x+dx, y+dy
        if in_bounds(nx, ny):
            yield nx, ny

# ----------- Data -----------
@dataclass
class Unit:
    id: int
    team: str  # "blue" or "red"
    x: int
    y: int
    max_hp: int = 20
    hp: int = 20
    atk: int = 7
    df: int = 2
    move: int = 4
    alive: bool = True

    def pos(self) -> Tuple[int,int]:
        return (self.x, self.y)

@dataclass
class GameState:
    units: List[Unit] = field(default_factory=list)
    winner: Optional[str] = None

    # Turn system
    turn_queue: deque = field(default_factory=deque)
    current_unit_id: Optional[int] = None
    last_round_last_unit_id: Optional[int] = None

    # UI / flow
    phase: str = "move_select"  # "move_select" | "menu" | "target_select"
    move_targets: List[Tuple[int,int]] = field(default_factory=list)
    attack_targets: List[Tuple[int,int]] = field(default_factory=list)
    message: str = "Battle start"
    cursor: Tuple[int,int] = (0,0)

    # Menu state
    menu_index: int = 0

    # Target-select state
    target_positions: List[Tuple[int,int]] = field(default_factory=list)
    target_index: int = 0

    # Preview position (visual only)
    preview_pos: Optional[Tuple[int,int]] = None
    start_pos: Optional[Tuple[int,int]] = None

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
                self.phase = "move_select"
                self.cursor = (u.x, u.y)
                self.start_pos = (u.x, u.y)
                self.preview_pos = (u.x, u.y)  # start preview at unit location
                self.move_targets = compute_move_range(self, u)
                self.attack_targets = compute_attack_range(self, u)
                self.menu_index = 0
                self.message = f"{u.team.capitalize()} unit #{u.id}'s turn"
                break

    def check_win(self):
        if not self.team_units("blue"):
            self.winner = "red"
            self.message = "Red wins! (R to restart)"
        elif not self.team_units("red"):
            self.winner = "blue"
            self.message = "Blue wins! (R to restart)"

# ----------- Game Logic -----------
def compute_move_range(gs: GameState, unit: Unit) -> List[Tuple[int,int]]:
    # Empty tiles within MOVE range (no obstacles yet)
    tiles = []
    occ = {(u.x, u.y) for u in gs.living() if u.id != unit.id}
    for x in range(GRID_W):
        for y in range(GRID_H):
            if (x, y) == unit.pos():
                continue
            if manhattan(unit.pos(), (x, y)) <= unit.move and (x, y) not in occ:
                tiles.append((x, y))
    return tiles

def compute_attack_range(gs: GameState, unit: Unit) -> List[Tuple[int,int]]:
    # Adjacent enemies only
    tiles = []
    for nx, ny in neighbors4(unit.x, unit.y):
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
        su.x, su.y = cx, cy
        gs.attack_targets = compute_attack_range(gs, su)
        open_menu(gs)

def open_menu(gs: GameState):
    gs.phase = "menu"
    gs.menu_index = 0
    gs.message = "Choose: Stay / Attack / Item / Magic"
    gs.preview_pos = None  # stop preview while in menu

def menu_confirm(gs: GameState):
    su = gs.current_unit()
    if not su:
        return
    choice = MENU_ITEMS[gs.menu_index]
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
    elif choice in ("Item", "Magic"):
        gs.message = f"{choice} not implemented."

def cancel_to_menu(gs: GameState):
    gs.phase = "menu"
    gs.message = "Choose: Stay / Attack / Item / Magic"

def perform_attack(gs: GameState):
    su = gs.current_unit()
    if not su or not gs.target_positions:
        return
    tx, ty = gs.target_positions[gs.target_index]
    tgt = gs.unit_at(tx, ty)
    if not tgt:
        gs.message = "Target invalid."
        cancel_to_menu(gs)
        return
    dmg = max(1, su.atk - tgt.df)
    tgt.hp -= dmg
    if tgt.hp <= 0:
        tgt.alive = False
    gs.message = f"Unit #{su.id} dealt {dmg} to Unit #{tgt.id}!"
    end_unit_action(gs)

def end_unit_action(gs: GameState):
    if gs.winner:
        return
    gs.move_targets = []
    gs.attack_targets = []
    gs.preview_pos = None
    gs.phase = "move_select"
    gs.check_win()
    if not gs.winner:
        gs.advance_turn()

def start_battle() -> GameState:
    units = []
    uid = 1
    blue_positions = [(1,1),(1,3),(2,2),(1,5)]
    for (x,y) in blue_positions:
        units.append(Unit(id=uid, team="blue", x=x, y=y))
        uid += 1
    red_positions = [(GRID_W-2,1),(GRID_W-2,3),(GRID_W-3,2),(GRID_W-2,5)]
    for (x,y) in red_positions:
        units.append(Unit(id=uid, team="red", x=x, y=y))
        uid += 1
    gs = GameState(units=units)
    gs.init_round_queue()
    gs.advance_turn()
    return gs

# ----------- Rendering to internal canvas -----------
def draw_grid(surf):
    for x in range(GRID_W):
        for y in range(GRID_H):
            rect = pygame.Rect(x*TILE_SIZE, y*TILE_SIZE, TILE_SIZE, TILE_SIZE)
            color = (60,60,60) if (x+y)%2==0 else (50,50,50)
            pygame.draw.rect(surf, color, rect)
            pygame.draw.rect(surf, DARK, rect, 1)

def draw_ranges(surf, gs: GameState):
    if gs.phase == "move_select":
        for (x,y) in gs.move_targets:
            rect = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
            rect.fill((*RANGE_MOVE, 80))
            surf.blit(rect, (x*TILE_SIZE, y*TILE_SIZE))
    for (x,y) in gs.attack_targets:
        rect = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
        rect.fill((*RANGE_ATK, 100))
        surf.blit(rect, (x*TILE_SIZE, y*TILE_SIZE))

def draw_units(surf, gs: GameState, font):
    current_id = gs.current_unit_id
    # Draw all non-current units normally
    for u in gs.units:
        if not u.alive or u.id == current_id:
            continue
        draw_unit_circle(surf, u, font)

    # Draw current unit either at preview or actual position
    cu = gs.current_unit()
    if cu and cu.alive:
        # Where to draw the current unit?
        if gs.phase == "move_select" and gs.preview_pos is not None:
            px, py = gs.preview_pos
            draw_unit_circle_at(surf, cu, font, px, py)
        else:
            draw_unit_circle(surf, cu, font)

def draw_unit_circle(surf, u: Unit, font):
    draw_unit_circle_at(surf, u, font, u.x, u.y)

def draw_unit_circle_at(surf, u: Unit, font, x: int, y: int):
    cx = x*TILE_SIZE + TILE_SIZE//2
    cy = y*TILE_SIZE + TILE_SIZE//2
    col = BLUE if u.team=="blue" else RED
    pygame.draw.circle(surf, col, (cx, cy), TILE_SIZE//3)
    # current unit outline if drawing at its real pos and it's the active unit
    # (we'll also outline the preview if active)
    # HP bar
    hp_ratio = max(0, u.hp) / u.max_hp
    bar_w = TILE_SIZE - 8
    bar_x = x*TILE_SIZE + 4
    bar_y = y*TILE_SIZE + TILE_SIZE - 12
    pygame.draw.rect(surf, BLACK, (bar_x, bar_y, bar_w, 8))
    pygame.draw.rect(surf, GREEN, (bar_x, bar_y, int(bar_w*hp_ratio), 8))

def draw_current_outline(surf, gs: GameState):
    cu = gs.current_unit()
    if not cu or not cu.alive:
        return
    # Outline at preview during move_select; otherwise at real position
    if gs.phase == "move_select" and gs.preview_pos is not None:
        x, y = gs.preview_pos
    else:
        x, y = cu.x, cu.y
    cx = x*TILE_SIZE + TILE_SIZE//2
    cy = y*TILE_SIZE + TILE_SIZE//2
    pygame.draw.circle(surf, YELLOW, (cx, cy), TILE_SIZE//3 + 4, 3)

def draw_cursor(surf, gs: GameState):
    x, y = gs.cursor
    rect = pygame.Rect(x*TILE_SIZE, y*TILE_SIZE, TILE_SIZE, TILE_SIZE)
    pygame.draw.rect(surf, CURSOR, rect, 3)

def draw_menu(surf, gs: GameState, font_big):
    if gs.phase != "menu":
        return
    panel_w, panel_h = 220, UI_H - 20
    panel_x, panel_y = 10, GRID_H*TILE_SIZE + 10
    pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))

    item_h = 28
    for i, label in enumerate(MENU_ITEMS):
        y = panel_y + 10 + i * item_h

        # selection background
        if i == gs.menu_index:
            sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, item_h)
            pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
            # pointer triangle
            px = panel_x + 12
            py = y + item_h // 2
            pygame.draw.polygon(surf, WHITE, [(px, py), (px+10, py-6), (px+10, py+6)])

        # label text
        color = MENU_HILITE if i == gs.menu_index else WHITE
        text = font_big.render(label, True, color)
        surf.blit(text, (panel_x + 28, y))

def draw_target_select(surf, gs: GameState):
    if gs.phase != "target_select":
        return
    if gs.target_positions:
        tx, ty = gs.target_positions[gs.target_index]
        rect = pygame.Rect(tx*TILE_SIZE, ty*TILE_SIZE, TILE_SIZE, TILE_SIZE)
        pygame.draw.rect(surf, YELLOW, rect, 4)

def draw_ui_bar(surf, gs: GameState, font_big):
    pygame.draw.rect(surf, (40,40,40), (0, GRID_H*TILE_SIZE, BASE_W, UI_H))
    msg = gs.message
    if gs.winner:
        msg += "  |  R: Restart"
    else:
        msg += "  |  Arrows: Move  Enter: Action/Menu  Space: End  R: Restart"
        if gs.phase == "target_select":
            msg += "  |  ←/→: Cycle  ESC: Back"
    text = font_big.render(msg, True, WHITE)
    # Leave room for the left menu panel
    surf.blit(text, (240, GRID_H*TILE_SIZE+22))

# ----------- Input helpers -----------
def mouse_to_grid(mx: int, my: int) -> Optional[Tuple[int,int]]:
    if my >= GRID_H*TILE_SIZE:
        return None
    gx, gy = mx // TILE_SIZE, my // TILE_SIZE
    if in_bounds(gx, gy):
        return (gx, gy)
    return None

def move_cursor(gs: GameState, dx: int, dy: int):
    x, y = gs.cursor
    nx, ny = x + dx, y + dy
    if in_bounds(nx, ny):
        gs.cursor = (nx, ny)
        # Update live preview during move_select
        if gs.phase == "move_select":
            cu = gs.current_unit()
            if cu:
                # Always preview at cursor (even if occupied/illegal); commit rules still enforced.
                gs.preview_pos = (nx, ny)

def handle_enter(gs: GameState):
    if gs.winner:
        return
    if gs.phase == "move_select":
        do_move_or_open_menu(gs)
    elif gs.phase == "menu":
        menu_confirm(gs)
    elif gs.phase == "target_select":
        perform_attack(gs)

# ----------- Main (with resizable window + scaling) -----------
def main():
    pygame.init()
    window = pygame.display.set_mode((BASE_W, BASE_H), pygame.RESIZABLE)
    pygame.display.set_caption("Tactics Sandbox - Resizable + Live Preview")
    clock = pygame.time.Clock()

    # We draw to this internal canvas, then scale to the window each frame
    canvas = pygame.Surface((BASE_W, BASE_H))
    font = pygame.font.SysFont(None, 18)
    font_big = pygame.font.SysFont(None, 24)

    gs = start_battle()

    running = True
    while running:
        _dt = clock.tick(FPS)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            elif event.type == pygame.VIDEORESIZE:
                # Just allow any size; we'll scale the canvas to fit
                window = pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)

            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_r:
                    gs = start_battle()
                elif gs.winner:
                    pass
                else:
                    if gs.phase == "target_select":
                        if event.key == pygame.K_LEFT and gs.target_positions:
                            gs.target_index = (gs.target_index - 1) % len(gs.target_positions)
                        elif event.key == pygame.K_RIGHT and gs.target_positions:
                            gs.target_index = (gs.target_index + 1) % len(gs.target_positions)
                        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            handle_enter(gs)
                        elif event.key == pygame.K_ESCAPE:
                            cancel_to_menu(gs)
                    else:
                        if event.key == pygame.K_LEFT:
                            move_cursor(gs, -1, 0)
                        elif event.key == pygame.K_RIGHT:
                            move_cursor(gs, 1, 0)
                        elif event.key == pygame.K_UP:
                            if gs.phase == "menu":
                                gs.menu_index = (gs.menu_index - 1) % len(MENU_ITEMS)
                            else:
                                move_cursor(gs, 0, -1)
                        elif event.key == pygame.K_DOWN:
                            if gs.phase == "menu":
                                gs.menu_index = (gs.menu_index + 1) % len(MENU_ITEMS)
                            else:
                                move_cursor(gs, 0, 1)
                        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            handle_enter(gs)
                        elif event.key == pygame.K_SPACE:
                            end_unit_action(gs)

            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not gs.winner:
                # Map window-space click to canvas-space
                win_w, win_h = window.get_size()
                scale_x = win_w / BASE_W
                scale_y = win_h / BASE_H
                mx, my = event.pos
                # Convert to canvas coords
                cx, cy = int(mx / scale_x), int(my / scale_y)

                if gs.phase == "target_select":
                    g = mouse_to_grid(cx, cy)
                    if g and g in gs.target_positions:
                        gs.target_index = gs.target_positions.index(g)
                        handle_enter(gs)
                else:
                    g = mouse_to_grid(cx, cy)
                    if g:
                        gs.cursor = g
                        if gs.phase == "move_select":
                            gs.preview_pos = g
                    handle_enter(gs)

        # ---- draw on internal canvas ----
        canvas.fill((25,25,25))
        draw_grid(canvas)
        draw_ranges(canvas, gs)
        draw_units(canvas, gs, font)
        draw_current_outline(canvas, gs)
        draw_cursor(canvas, gs)
        draw_target_select(canvas, gs)
        draw_ui_bar(canvas, gs, font_big)
        draw_menu(canvas, gs, font_big)

        # ---- scale to window ----
        win_w, win_h = window.get_size()
        scaled = pygame.transform.smoothscale(canvas, (win_w, win_h))
        window.blit(scaled, (0, 0))
        pygame.display.flip()

    pygame.quit()

if __name__ == "__main__":
    main()
