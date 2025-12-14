# pyningforce/scenes/battle.py
import pygame
from typing import Optional, Tuple
from ..engine import (
    GameState, start_battle,
    compute_move_range, compute_attack_range,
    do_move_or_open_menu, menu_confirm, cancel_to_menu,
    perform_attack, end_unit_action, Grid, TERRAIN
)
from ..render.assets import load_tile_images, load_character_images

TILE_SIZE = 64
MENU_ITEMS = ["Stay","Attack","Item","Magic"]
ITEM_H = 28
UI_PADDING = 10

# Colors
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
MENU_SEL_BG = (70, 100, 160)

def in_bounds(cols:int, rows:int, x:int, y:int) -> bool:
    return 0 <= x < cols and 0 <= y < rows

def mouse_to_grid(cols:int, rows:int, mx: int, my: int) -> Optional[Tuple[int,int]]:
    if my >= rows*TILE_SIZE: return None
    gx, gy = mx // TILE_SIZE, my // TILE_SIZE
    return (gx, gy) if in_bounds(cols, rows, gx, gy) else None

class BattleScene:
    def __init__(self):
        self.gs: GameState = start_battle("map01.json")
        self.cols, self.rows = self.gs.grid.w, self.gs.grid.h

        panel_h_needed = UI_PADDING + len(MENU_ITEMS)*ITEM_H + UI_PADDING
        self.UI_H = max(150, panel_h_needed + 10)
        self.BASE_W = self.cols * TILE_SIZE
        self.BASE_H = self.rows * TILE_SIZE + self.UI_H

        self.window = pygame.display.set_mode((self.BASE_W, self.BASE_H), pygame.RESIZABLE)
        pygame.display.set_caption("PyningForce - Battle")
        self.clock = pygame.time.Clock()
        self.canvas = pygame.Surface((self.BASE_W, self.BASE_H))
        self.font = pygame.font.SysFont(None, 18)
        self.font_big = pygame.font.SysFont(None, 24)

        # Load images
        self.tile_images = load_tile_images(TILE_SIZE)
        self.char_images = load_character_images(map_size=TILE_SIZE, battle_size=256)

        # prime ranges
        su = self.gs.current_unit()
        if su:
            self.gs.move_targets = compute_move_range(self.gs, su)
            self.gs.attack_targets = compute_attack_range(self.gs, su)
            # ensure cursor/preview on start
            self.gs.cursor = (su.x, su.y)
            self.gs.preview_pos = (su.x, su.y)

    # ---- draw helpers (canvas space) ----
    def draw_grid(self, surf):
        for x in range(self.cols):
            for y in range(self.rows):
                rect = pygame.Rect(x*TILE_SIZE, y*TILE_SIZE, TILE_SIZE, TILE_SIZE)
                code = self.gs.grid.tiles[y][x]
                img = self.tile_images.get(code)
                if img:
                    surf.blit(img, rect.topleft)
                else:
                    info = self.gs.grid.terrain_info(x, y)
                    pygame.draw.rect(surf, info["color"], rect)
                pygame.draw.rect(surf, DARK, rect, 1)

    def draw_ranges(self, surf):
        # movement (including start tile)
        if self.gs.phase == "move_select":
            for (x,y) in self.gs.move_targets:
                overlay = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
                overlay.fill((*RANGE_MOVE, 80))
                surf.blit(overlay, (x*TILE_SIZE, y*TILE_SIZE))
            su = self.gs.current_unit()
            if su:
                overlay = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
                overlay.fill((*RANGE_MOVE, 80))
                surf.blit(overlay, (su.x*TILE_SIZE, su.y*TILE_SIZE))
        # attackables
        for (x,y) in self.gs.attack_targets:
            overlay = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
            overlay.fill((*RANGE_ATK, 100))
            surf.blit(overlay, (x*TILE_SIZE, y*TILE_SIZE))

    def _draw_unit(self, surf, u, x, y):
        rect = pygame.Rect(x*TILE_SIZE, y*TILE_SIZE, TILE_SIZE, TILE_SIZE)
        drawn = False
        if getattr(u, "sprite", None):
            pair = self.char_images.get_pair(u.sprite)
            img = pair.get("map")
            if img:
                surf.blit(img, rect.topleft)
                drawn = True
        if not drawn:
            # fallback: colored circle
            cx = rect.x + TILE_SIZE//2
            cy = rect.y + TILE_SIZE//2
            col = BLUE if u.team=="blue" else RED
            pygame.draw.circle(surf, col, (cx, cy), TILE_SIZE//3)

        # HP bar
        hp_ratio = max(0, u.hp) / max(1, u.max_hp)
        bar_w = TILE_SIZE - 8
        bar_x = rect.x + 4
        bar_y = rect.y + TILE_SIZE - 12
        pygame.draw.rect(surf, BLACK, (bar_x, bar_y, bar_w, 8))
        pygame.draw.rect(surf, GREEN, (bar_x, bar_y, int(bar_w*hp_ratio), 8))

    def draw_units(self, surf):
        cu = self.gs.current_unit()
        current_id = cu.id if cu else None
        # draw others
        for u in self.gs.units:
            if not u.alive or u.id == current_id: continue
            self._draw_unit(surf, u, u.x, u.y)
        # draw current (preview follows cursor)
        if cu and cu.alive:
            if self.gs.phase == "move_select" and self.gs.preview_pos is not None:
                px, py = self.gs.preview_pos
                self._draw_unit(surf, cu, px, py)
            else:
                self._draw_unit(surf, cu, cu.x, cu.y)
            # outline current
            if self.gs.phase == "move_select" and self.gs.preview_pos is not None:
                x, y = self.gs.preview_pos
            else:
                x, y = cu.x, cu.y
            cx = x*TILE_SIZE + TILE_SIZE//2
            cy = y*TILE_SIZE + TILE_SIZE//2
            pygame.draw.circle(surf, YELLOW, (cx, cy), TILE_SIZE//3 + 4, 3)

    def draw_cursor(self, surf):
        x, y = self.gs.cursor
        rect = pygame.Rect(x*TILE_SIZE, y*TILE_SIZE, TILE_SIZE, TILE_SIZE)
        pygame.draw.rect(surf, CURSOR, rect, 3)

    def draw_menu(self, surf):
        if self.gs.phase != "menu": return
        panel_w = 220
        panel_h = min(self.UI_H - 20, UI_PADDING + len(MENU_ITEMS)*ITEM_H + UI_PADDING)
        panel_x, panel_y = 10, self.rows*TILE_SIZE + 10

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))

        # Header with unit name/class (NEW)
        u = self.gs.current_unit()
        items_top = panel_y + 10
        if u:
            header = f"{u.name}  ({u.class_name})"
            pygame.draw.rect(surf, (55,55,65), (panel_x, panel_y, panel_w, 28))
            header_text = self.font_big.render(header, True, WHITE)
            surf.blit(header_text, (panel_x + 10, panel_y + 4))
            items_top = panel_y + 34

        # Items
        for i, label in enumerate(MENU_ITEMS):
            y = items_top + UI_PADDING + i * ITEM_H
            if i == self.gs.menu_index:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, ITEM_H)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12; py = y + ITEM_H // 2
                pygame.draw.polygon(surf, WHITE, [(px, py), (px+10, py-6), (px+10, py+6)])
            color = MENU_HILITE if i == self.gs.menu_index else WHITE
            text = self.font_big.render(label, True, color)
            surf.blit(text, (panel_x + 28, y))

    def draw_target_select(self, surf):
        if self.gs.phase != "target_select": return
        if self.gs.target_positions:
            tx, ty = self.gs.target_positions[self.gs.target_index]
            rect = pygame.Rect(tx*TILE_SIZE, ty*TILE_SIZE, TILE_SIZE, TILE_SIZE)
            pygame.draw.rect(surf, YELLOW, rect, 4)

    def draw_ui_bar(self, surf):
        pygame.draw.rect(surf, (40,40,40), (0, self.rows*TILE_SIZE, self.BASE_W, self.UI_H))
        msg = self.gs.message
        if self.gs.winner:
            msg += "  |  R: Restart"
        else:
            msg += "  |  Arrows: Move  Enter: Action/Menu  Space: End  R: Restart"
            if self.gs.phase == "target_select":
                msg += "  |  ←/→: Cycle  ESC: Back"
        text = self.font_big.render(msg, True, WHITE)
        surf.blit(text, (260, self.rows*TILE_SIZE + 22))

    # ---- input helpers ----
    def _valid_move_set(self):
        """Tiles the cursor is allowed to occupy during move_select."""
        su = self.gs.current_unit()
        allowed = set(self.gs.move_targets)
        if su:
            allowed.add((su.x, su.y))  # start tile
            # allow stepping onto friendly-occupied tiles (but not ending turn there)
            for u in self.gs.units:
                if u.alive and u.team == su.team and u.id != su.id:
                    allowed.add((u.x, u.y))
        return allowed

    def _update_preview_if_valid(self, nx: int, ny: int):
        if self.gs.phase != "move_select":
            return
        su = self.gs.current_unit()
        if not su:
            return
        if (nx, ny) in self._valid_move_set():
            self.gs.preview_pos = (nx, ny)

    def move_cursor(self, dx: int, dy: int):
        x, y = self.gs.cursor
        nx, ny = x + dx, y + dy
        if not (0 <= nx < self.cols and 0 <= ny < self.rows):
            return
        if self.gs.phase == "move_select":
            if (nx, ny) in self._valid_move_set():
                self.gs.cursor = (nx, ny)
                self.gs.preview_pos = (nx, ny)
        else:
            # menu uses up/down, target-select uses left/right
            pass

    def handle_enter(self):
        if self.gs.winner: return
        if self.gs.phase == "move_select":
            do_move_or_open_menu(self.gs)
        elif self.gs.phase == "menu":
            menu_confirm(self.gs)
        elif self.gs.phase == "target_select":
            perform_attack(self.gs)

    # ---- main loop ----
    def run(self):
        running = True
        while running:
            _dt = self.clock.tick(60)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    self.window = pygame.display.set_mode(event.size, pygame.RESIZABLE)
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_r:
                        self.gs = start_battle("map01.json")
                        self.cols, self.rows = self.gs.grid.w, self.gs.grid.h
                        su = self.gs.current_unit()
                        if su:
                            self.gs.move_targets = compute_move_range(self.gs, su)
                            self.gs.attack_targets = compute_attack_range(self.gs, su)
                            self.gs.preview_pos = (su.x, su.y)
                            self.gs.cursor = (su.x, su.y)
                    elif self.gs.winner:
                        pass
                    else:
                        if self.gs.phase == "target_select":
                            if event.key == pygame.K_LEFT and self.gs.target_positions:
                                self.gs.target_index = (self.gs.target_index - 1) % len(self.gs.target_positions)
                            elif event.key == pygame.K_RIGHT and self.gs.target_positions:
                                self.gs.target_index = (self.gs.target_index + 1) % len(self.gs.target_positions)
                            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                                self.handle_enter()
                            elif event.key == pygame.K_ESCAPE:
                                cancel_to_menu(self.gs)
                        else:
                            if event.key == pygame.K_LEFT:
                                self.move_cursor(-1, 0)
                            elif event.key == pygame.K_RIGHT:
                                self.move_cursor(1, 0)
                            elif event.key == pygame.K_UP:
                                if self.gs.phase == "menu":
                                    self.gs.menu_index = (self.gs.menu_index - 1) % len(MENU_ITEMS)
                                else:
                                    self.move_cursor(0, -1)
                            elif event.key == pygame.K_DOWN:
                                if self.gs.phase == "menu":
                                    self.gs.menu_index = (self.gs.menu_index + 1) % len(MENU_ITEMS)
                                else:
                                    self.move_cursor(0, 1)
                            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                                self.handle_enter()
                            elif event.key == pygame.K_SPACE:
                                end_unit_action(self.gs)

                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not self.gs.winner:
                    win_w, win_h = self.window.get_size()
                    scale_x = win_w / self.BASE_W
                    scale_y = win_h / self.BASE_H
                    mx, my = event.pos
                    cx, cy = int(mx / scale_x), int(my / scale_y)
                    g = mouse_to_grid(self.cols, self.rows, cx, cy)
                    if self.gs.phase == "target_select":
                        if g and g in self.gs.target_positions:
                            self.gs.target_index = self.gs.target_positions.index(g)
                    else:
                        if self.gs.phase == "move_select":
                            # only allow clicking legal tiles
                            if g and g in self._valid_move_set():
                                self.gs.cursor = g
                                self.gs.preview_pos = g
                                # click acts like Enter; remove next line if you prefer not to auto-confirm
                                self.handle_enter()
                        else:
                            if g:
                                self.gs.cursor = g
                            self.handle_enter()

            # refresh ranges each new turn / after moves
            su = self.gs.current_unit()
            if su and self.gs.phase == "move_select":
                if not self.gs.move_targets or not self.gs.attack_targets:
                    self.gs.move_targets = compute_move_range(self.gs, su)
                    self.gs.attack_targets = compute_attack_range(self.gs, su)
                if self.gs.preview_pos is None:
                    self.gs.preview_pos = (su.x, su.y)
                    self.gs.cursor = (su.x, su.y)
                if self.gs.preview_pos != self.gs.cursor:
                    self.gs.preview_pos = self.gs.cursor

            # draw on canvas
            self.canvas.fill((25,25,25))
            self.draw_grid(self.canvas)
            self.draw_ranges(self.canvas)
            self.draw_units(self.canvas)
            self.draw_cursor(self.canvas)
            self.draw_target_select(self.canvas)
            self.draw_ui_bar(self.canvas)
            self.draw_menu(self.canvas)

            # scale to window
            win_w, win_h = self.window.get_size()
            scaled = pygame.transform.smoothscale(self.canvas, (win_w, win_h))
            self.window.blit(scaled, (0, 0))
            pygame.display.flip()
