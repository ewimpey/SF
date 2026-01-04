# pyningforce/scenes/battle.py
import pygame
import os
from typing import Optional, Tuple
import json
from importlib.resources import files

from ..engine import (
    GameState, start_battle,
    compute_move_range, compute_attack_range,
    do_move_or_open_menu, menu_confirm, cancel_to_menu, cancel_menu_to_move,
    perform_attack, end_unit_action, Grid, TERRAIN, get_weapon_name,
    apply_item_effect, get_item_name, cancel_item_to_menu, compute_item_targets,
    compute_spell_targets, apply_spell_effect, get_spell_name, cancel_spell_to_menu,
    get_spell_profile
)
from ..engine.saveio import save_profile, load_profile, list_profiles

from ..render.assets import load_tile_images, load_character_images
from ..engine.actions import ai_plan_turn, a_star
from ..render.effects import get_frames as get_effect_frames

from ..engine.weapons import get_weapon_profile
from ..engine.items import get_item_profile
from ..engine.magic import get_spell_profile
from ..engine.leveling import grant_exp, level_up
from ..engine.actions import compute_spell_area


# For development w Chapter 0:
CH0_MAPS = ["map01.json", "map02.json", "map03.json"]


TILE_SIZE = 96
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
    def __init__(self, map_name: str = "map01.json"):
        self.map_name = map_name
        self.gs: GameState = start_battle(self.map_name)
        self.cols, self.rows = self.gs.grid.w, self.gs.grid.h

        # save profile
        self.profile = None
        self.profiles = list_profiles()   # dynamic list
        if not self.profiles:
            self.profile = "default"
        else:
            self.profile = self.profiles[0]
        


        # --- Visual-only map overlays ("decor") ---
        self.map_data = self._load_map_json(self.map_name)
        self.decor = self.map_data.get("decor", []) or []

        # key -> base Surface (square), plus a (key,w,h)->scaled cache
        self.decor_base = self._build_placeholder_decor_base()
        self._decor_scaled_cache: dict[tuple[str, int, int], pygame.Surface] = {}


        # UI height should be big enough for header + 4 menu items + padding
        HEADER_H = 28
        self.UI_H = max(170, HEADER_H + UI_PADDING + len(MENU_ITEMS) * ITEM_H + UI_PADDING + 20)

        WIN_W, WIN_H = 1024, 768  # tweak as you like
        self.window = pygame.display.set_mode((WIN_W, WIN_H), pygame.RESIZABLE)
        pygame.display.set_caption("PyningForce - Battle")
        self.clock = pygame.time.Clock()

        # Treat BASE_* as the "canvas" size we draw into (and later scale, for now)
        self.BASE_W = WIN_W
        self.BASE_H = WIN_H

        # Viewport = top portion of window (map view area)
        self.view_w = self.BASE_W
        self.view_h = self.BASE_H - self.UI_H
        self.ui_y = self.view_h  # UI starts here

        # Camera in pixels (top-left of viewport in map pixels)
        self.cam_x = 0
        self.cam_y = 0

        self.canvas = pygame.Surface((self.BASE_W, self.BASE_H))

        self.font = pygame.font.SysFont(None, 18)
        self.font_big = pygame.font.SysFont(None, 24)

        self.inspect_scroll = 0

        self.text_pages = [
            "Pyning Force: Chapter 0",
            "The Training Grounds.\n\nPress Enter to begin."
        ]
        self.text_index = 0

        # Enter text mode at boot
        self.gs.phase = "text"
        self.gs.message = self.text_pages[self.text_index]


        # Load images
        self.tile_images = load_tile_images(TILE_SIZE)
        self.char_images = load_character_images(map_size=TILE_SIZE, battle_size=256)

        # Load effect frames
        self.active_effects = []

        # prime ranges
        su = self.gs.current_unit()
        if su:
            self.gs.move_targets = compute_move_range(self.gs, su)
            self.gs.attack_targets = compute_attack_range(self.gs, su)
            # ensure cursor/preview on start
            self.gs.cursor = (su.x, su.y)
            self.gs.preview_pos = (su.x, su.y)

        # --- AI animation state ---
        self.ai_path = []              # list[(x,y)]
        self.ai_targets = []           # list[(x,y)]
        self.ai_next_step_ms = 0       # timer
        self.ai_step_delay = 150       # ms per tile
        self.ai_pause_after_move = 250 # ms
        self.ai_pause_until_ms = 0

        # --- Attack message/animation sequencing ---
        self.attack_steps = []          # list[callable]
        self.attack_next_ms = 0
        self.attack_step_delay = 1050    # ms between message steps

    def continue_to_next_battle(self):
        # Determine current index from map
        cur_idx = self._chapter0_index_for_map(self.map_name)
        next_idx = cur_idx + 1

        if next_idx >= len(CH0_MAPS):
            # Chapter complete: clear snapshot by saving a fresh state at end (optional)
            self.gs.message = "Chapter 0 complete! (R to restart)"
            return

        next_map = CH0_MAPS[next_idx]

        # Build roster from CURRENT blue units (persist growth/items)
        blue_units = [u for u in self.gs.units if u.team == "blue" and u.alive]
        self._heal_force_full(blue_units)

        # Start next battle using that roster
        new_gs = start_battle(next_map, blue_override_units=blue_units)

        # Save: campaign advanced + snapshot is now the new battle
        campaign = {"chapter0_index": next_idx}
        save_profile(self.profile, new_gs, next_map, campaign=campaign)

        # Apply to current scene
        self.apply_loaded_snapshot(next_map, new_gs)
        self.gs.message = f"Battle {next_idx + 1} begins!"
        
    def _heal_force_full(self, units):
        for u in units:
            u.hp = u.max_hp
            u.mp = u.max_mp

    def _chapter0_index_for_map(self, map_name: str) -> int:
        try:
            return CH0_MAPS.index(map_name)
        except ValueError:
            return 0
    
    def apply_loaded_snapshot(self, loaded_map: str, loaded_gs):
        """
        Apply a loaded battle snapshot to this scene.
        Keeps all non-engine rendering stuff (fonts, window, etc.) intact.
        """
        self.map_name = loaded_map
        self.gs = loaded_gs

        # Reload visual-only map data (decor overlays)
        self.map_data = self._load_map_json(self.map_name)
        self.decor = self.map_data.get("decor", []) or []
        self._decor_scaled_cache.clear()

        # Refresh dimensions
        self.cols, self.rows = self.gs.grid.w, self.gs.grid.h

        # Put cursor on the current unit for a nice resume feel
        su = self.gs.current_unit()
        if su:
            self.gs.cursor = (su.x, su.y)
            self.gs.preview_pos = (su.x, su.y)

    def _load_map_json(self, name: str) -> dict:
        """
        Load map json from the packaged content folder (same place start_battle uses).
        Visual-only usage: decor overlays, etc.
        """
        p = files("pyningforce.content.maps").joinpath(name)
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _build_placeholder_decor_base(self) -> dict[str, pygame.Surface]:
        """
        Placeholder square "assets" (no file required).
        When you later add a real square PNG, you can swap this loader.
        """
        out: dict[str, pygame.Surface] = {}

        # A simple "chunky wall" placeholder: dark stone with lighter blocks.
        s = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
        s.fill((55, 55, 60))

        # fake bricks
        brick = (75, 75, 85)
        mortar = (35, 35, 40)
        step = TILE_SIZE // 4
        for by in range(0, TILE_SIZE, step):
            offset = 0 if (by // step) % 2 == 0 else step // 2
            for bx in range(-offset, TILE_SIZE, step):
                r = pygame.Rect(bx + 2, by + 2, step - 4, step - 4)
                pygame.draw.rect(s, brick, r, border_radius=3)
                pygame.draw.rect(s, mortar, r, 2, border_radius=3)

        # slight highlight
        pygame.draw.rect(s, (110, 110, 125), pygame.Rect(2, 2, TILE_SIZE - 4, TILE_SIZE - 4), 2, border_radius=6)

        out["wall_chunk"] = s
        return out

    def _get_decor_image(self, key: str, w_tiles: int, h_tiles: int) -> pygame.Surface | None:
        base = self.decor_base.get(key)
        if not base:
            return None

        cache_key = (key, int(w_tiles), int(h_tiles))
        if cache_key in self._decor_scaled_cache:
            return self._decor_scaled_cache[cache_key]

        target_w = int(w_tiles) * TILE_SIZE
        target_h = int(h_tiles) * TILE_SIZE
        img = pygame.transform.smoothscale(base, (target_w, target_h))
        self._decor_scaled_cache[cache_key] = img
        return img

    
    def _unit_fx(self, u) -> str:
        """
        Per-character fallback FX.
        Uses u.fx (your Unit model has fx), with a couple optional aliases.
        """
        if not u:
            return "slash"

        # Prefer the canonical field you already have on Unit
        v = getattr(u, "fx", None)
        if isinstance(v, str) and v.strip():
            return v.strip()

        # Optional aliases if you ever add them later
        for attr in ("attack_fx", "default_fx"):
            v = getattr(u, attr, None)
            if isinstance(v, str) and v.strip():
                return v.strip()

        return "slash"



    def fx_for_attack(self, attacker) -> str:
        """
        Attack FX:
        - weapon profile fx if weapon equipped
        - else character fx
        - fallback slash
        """
        if not attacker:
            return "slash"

        wkey = getattr(attacker, "weapon", None)
        if isinstance(wkey, str) and wkey.strip():
            prof = get_weapon_profile(wkey)
            fx = prof.get("fx")
            if isinstance(fx, str) and fx.strip():
                return fx.strip()

        return self._unit_fx(attacker)


    def fx_for_item(self, user, item_key: str) -> str:
        """
        Item FX:
        - item profile fx
        - else character fx
        - fallback slash
        """
        prof = get_item_profile(item_key)
        fx = prof.get("fx")
        if isinstance(fx, str) and fx.strip():
            return fx.strip()
        return self._unit_fx(user)


    def fx_for_spell(self, caster, spell_key: str) -> str:
        """
        Spell FX:
        - spell profile fx
        - else caster fx
        - fallback slash
        """
        prof = get_spell_profile(spell_key)
        fx = prof.get("fx")
        if isinstance(fx, str) and fx.strip():
            return fx.strip()
        return self._unit_fx(caster)


    def start_ai_turn(self):
        su = self.gs.current_unit()
        if not su or self.gs.winner or su.team != "red":
            return False

        plan = ai_plan_turn(self.gs)
        if not plan:
            return False

        dest, targets = plan
        self.ai_targets = targets

        # Build a path (includes start); if dest==start, path will be [start]
        path = a_star(self.gs.grid, su, (su.x, su.y), dest)
        self.ai_path = path if path else [(su.x, su.y)]

        self.gs.phase = "ai_moving"
        self.ai_next_step_ms = pygame.time.get_ticks() + self.ai_step_delay
        self.gs.log(f"{su.name} is thinking...")
        return True
    
    def tick_ai(self):
        su = self.gs.current_unit()
        if not su or self.gs.winner or su.team != "red":
            return

        now = pygame.time.get_ticks()

        if self.gs.phase == "ai_moving":
            if now < self.ai_next_step_ms:
                return

            # If we have more than 1 point, step to the next
            if len(self.ai_path) > 1:
                # pop next step (index 1), keep remaining
                nx, ny = self.ai_path[1]

                occ = {(u.x, u.y) for u in self.gs.living() if u.id != su.id}
                if (nx, ny) in occ:
                    # Path got blocked mid-walk; stop moving and continue with turn.
                    # Next AI turn will replan with the new board state.
                    self.ai_path = [(su.x, su.y)]
                    self.gs.phase = "ai_pause"
                    self.ai_pause_until_ms = now + self.ai_pause_after_move
                    return
                
                self.ai_path = self.ai_path[1:]
                su.x, su.y = nx, ny
                self.gs.cursor = (nx, ny)
                self.gs.preview_pos = (nx, ny)
                self.gs.message = f"{su.name} moves..."
                self.ai_next_step_ms = now + self.ai_step_delay
                return

            # done moving
            self.gs.phase = "ai_pause"
            self.ai_pause_until_ms = now + self.ai_pause_after_move
            return

        if self.gs.phase == "ai_pause":
            if now < self.ai_pause_until_ms:
                return

            # Attack if possible from current position
            targets_now = compute_attack_range(self.gs, su)
            if targets_now:
                # pick lowest HP target
                def key(pos):
                    t = self.gs.unit_at(pos[0], pos[1])
                    return (t.hp if t else 9999, pos[1], pos[0])

                targets_now = sorted(targets_now, key=key)
                target = targets_now[0]

                # Stage the same attack sequence as the player
                self.start_attack_sequence(su, target)
                return

            # otherwise wait/end
            self.gs.log(f"{su.name} waits.")
            end_unit_action(self.gs)
            return


    def start_attack_sequence(self, attacker, target_pos):
        """
        Stage an attack as:
        1) "A attacks B!"
        2) pause
        3) "B takes X damage."
        4) pause
        5) "B is exhausted!" (if dead) + end turn
        """
        tx, ty = target_pos
        tgt = self.gs.unit_at(tx, ty)
        if not tgt or not tgt.alive:
            self.gs.log("Target invalid.")
            # If this came from player targeting, go back to menu
            if self.gs.phase == "target_select":
                cancel_to_menu(self.gs)
            return

        # Deterministic MVP damage (same as old perform_attack)
        base = attacker.attack - tgt.defense
        dmg = max(1, base)

        def step1():
            self.gs.log(f"{attacker.name} attacks {tgt.name}!")

        def step_fx():
            fx = self.fx_for_attack(attacker)
            
            self.gs.message = ""
            self.play_effect(self.fx_for_attack(attacker), (tx, ty))


        def step2():
            tgt.hp -= dmg
            self.gs.log(f"{tgt.name} takes {dmg} damage.")

        def step3_exp():
            # EXP: on hit (blue team only for Chapter 0)
            if attacker.team == "blue" and tgt.team != attacker.team:
                gained, leveled_msgs = grant_exp(attacker, 20)
                if gained:
                    self.gs.log(f"{attacker.name} gains {gained} EXP.")
                for m in leveled_msgs:
                    self.gs.log(m)



        def step_exhausted_if_dead():
            # Only show this message if the target died
            if tgt.hp <= 0 and tgt.alive:
                tgt.alive = False
                self.gs.log(f"{tgt.name} is exhausted!")

                # EXP: kill bonus
                if attacker.team == "blue" and tgt.team != attacker.team:
                    gained, leveled_msgs = grant_exp(attacker, 20)
                    if gained:
                        self.gs.log(f"{attacker.name} gains {gained} EXP.")
                    for m in leveled_msgs:
                        self.gs.log(m)
            else:
                # If not dead, keep the last message on screen by doing nothing
                # (we still want a pause before ending the action)
                pass

        def step_end():
            end_unit_action(self.gs)

        self.attack_steps = [
            (step1, self.attack_step_delay),
            (step_fx, 400),
            (step2, self.attack_step_delay),
            (step3_exp, self.attack_step_delay),
            (step_exhausted_if_dead, self.attack_step_delay),
            (step_end, 0),
        ]

        self.gs.phase = "attack_anim"
        self.attack_next_ms = pygame.time.get_ticks()
    
    def start_item_sequence(self, user, target_pos, item_key: str):
        tx, ty = target_pos
        tgt = self.gs.unit_at(tx, ty)
        if not tgt or not tgt.alive:
            self.gs.log("Target invalid.")
            cancel_item_to_menu(self.gs)
            return

        item_name = get_item_name(item_key)

        def step1():
            self.gs.log(f"{user.name} uses {item_name} on {tgt.name}!")

        def step_fx():
            # hide the message box during the FX beat
            self.gs.message = ""
            self.play_effect(self.fx_for_item(user, item_key), (tx, ty))

        def step2():
            healed = apply_item_effect(self.gs, user, tgt, item_key)
            if healed > 0:
                self.gs.log(f"{tgt.name} recovers {healed} HP.")
            else:
                self.gs.log(f"{tgt.name} is already at full HP.")

        def step_end():
            self.gs.item_key = None
            end_unit_action(self.gs)

        # 8 frames * 50ms = 400ms for slash-ish FX
        fx_delay_ms = 400

        self.attack_steps = [
            (step1, self.attack_step_delay),
            (step_fx, fx_delay_ms),
            (step2, self.attack_step_delay),
            (step_end, 0),
        ]

        self.gs.phase = "attack_anim"
        self.attack_next_ms = pygame.time.get_ticks()


    def start_spell_sequence(self, caster, target_pos, spell_key: str):
        tx, ty = target_pos
        tgt = self.gs.unit_at(tx, ty)
        if not tgt or not tgt.alive:
            self.gs.log("Target invalid.")
            cancel_spell_to_menu(self.gs)
            return

        spell_name = get_spell_name(spell_key)

        def step1():
            self.gs.log(f"{caster.name} casts {spell_name} on {tgt.name}!")

        def step_fx():
            # Hide the message box for the FX beat
            self.gs.message = ""
            self.play_effect(self.fx_for_spell(caster, spell_key), (tx, ty))

        def step2():
            res = apply_spell_effect(self.gs, caster, tgt, spell_key)
            if not res.get("ok", True):
                self.gs.log(res.get("reason", "Spell failed."))
                return

            kind = res.get("kind")
            amt = int(res.get("amount", 0))

            if kind == "heal":
                if amt > 0:
                    self.gs.log(f"{tgt.name} recovers {amt} HP.")
                else:
                    self.gs.log(f"{tgt.name} is already at full HP.")
            elif kind == "damage":
                self.gs.log(f"{tgt.name} takes {amt} damage.")
            else:
                self.gs.log("Nothing happens.")

        def step_exhausted_if_dead():
            if tgt.hp <= 0 and tgt.alive:
                tgt.alive = False
                self.gs.log(f"{tgt.name} is exhausted!")

        def step_end():
            self.gs.spell_key = None
            end_unit_action(self.gs)

        # 10 frames * 50ms = ~500ms. Use 520ms for a little breathing room.
        fx_delay_ms = 520

        self.attack_steps = [
            (step1, self.attack_step_delay),
            (step_fx, fx_delay_ms),
            (step2, self.attack_step_delay),
            (step_exhausted_if_dead, self.attack_step_delay),
            (step_end, 0),
        ]

        self.gs.phase = "attack_anim"
        self.attack_next_ms = pygame.time.get_ticks()


    def tick_attack_sequence(self):
        if self.gs.phase != "attack_anim":
            return
        now = pygame.time.get_ticks()
        if now < self.attack_next_ms:
            return
        if not self.attack_steps:
            # safety: return control
            self.gs.phase = "move_select"
            return

        step = self.attack_steps.pop(0)

        # Support either:
        #  - callable steps (old behavior, uses self.attack_step_delay)
        #  - (callable, delay_ms) tuples (new behavior)
        if isinstance(step, tuple):
            fn, delay_ms = step
        else:
            fn, delay_ms = step, self.attack_step_delay

        fn()
        self.attack_next_ms = now + int(delay_ms)


    def _inventory_stacks(self, u):
        """
        Return a deterministic list of (item_key, count) for the unit's inventory.
        Sorted by item display name, then key.
        """
        inv = getattr(u, "inventory", []) if u else []
        counts = {}
        for k in inv:
            counts[k] = counts.get(k, 0) + 1

        stacks = [(k, c) for k, c in counts.items()]

        # Deterministic sort for stable UX
        stacks.sort(key=lambda kc: (get_item_name(kc[0]).lower(), kc[0]))
        return stacks

    def _stack_keys(self, keys: list[str]) -> list[tuple[str, int]]:
        """Return deterministic list of (key, count) sorted by pretty name then key."""
        counts: dict[str, int] = {}
        for k in keys or []:
            counts[k] = counts.get(k, 0) + 1

        stacks = [(k, c) for k, c in counts.items()]

        def pretty(k: str) -> str:
            # try to use existing name helpers; fall back to key
            try:
                return get_item_name(k)
            except Exception:
                try:
                    return get_spell_name(k)
                except Exception:
                    return k

        stacks.sort(key=lambda kc: (pretty(kc[0]).lower(), kc[0]))
        return stacks


    def _format_stacks(self, stacks: list[tuple[str, int]], kind: str) -> list[str]:
        """
        kind: 'item' or 'spell'
        Returns a list of display lines like 'Medical Herb x2'
        """
        out: list[str] = []
        for k, c in stacks:
            if kind == "item":
                name = get_item_name(k)
            else:
                name = get_spell_name(k)
            out.append(f"{name} x{c}" if c > 1 else name)
        return out

    # ---- draw helpers (canvas space) ----
    def update_camera_to_cursor(self, margin_tiles: int = 2):
        cx, cy = self.gs.cursor
        margin = margin_tiles * TILE_SIZE

        cur_px_x = cx * TILE_SIZE + TILE_SIZE // 2
        cur_px_y = cy * TILE_SIZE + TILE_SIZE // 2

        # Desired cursor bounds inside viewport
        left = self.cam_x + margin
        right = self.cam_x + self.view_w - margin
        top = self.cam_y + margin
        bottom = self.cam_y + self.view_h - margin

        if cur_px_x < left:
            self.cam_x = cur_px_x - margin
        elif cur_px_x > right:
            self.cam_x = cur_px_x - (self.view_w - margin)

        if cur_px_y < top:
            self.cam_y = cur_px_y - margin
        elif cur_px_y > bottom:
            self.cam_y = cur_px_y - (self.view_h - margin)

        # Clamp camera to map bounds
        map_w_px = self.cols * TILE_SIZE
        map_h_px = self.rows * TILE_SIZE
        self.cam_x = max(0, min(self.cam_x, map_w_px - self.view_w))
        self.cam_y = max(0, min(self.cam_y, map_h_px - self.view_h))
    
    def draw_grid(self, surf):
        x0 = max(0, self.cam_x // TILE_SIZE)
        y0 = max(0, self.cam_y // TILE_SIZE)
        x1 = min(self.cols, x0 + self.view_w // TILE_SIZE + 2)
        y1 = min(self.rows, y0 + self.view_h // TILE_SIZE + 2)

        for x in range(x0, x1):
            for y in range(y0, y1):
                sx = x * TILE_SIZE - self.cam_x
                sy = y * TILE_SIZE - self.cam_y
                rect = pygame.Rect(sx, sy, TILE_SIZE, TILE_SIZE)

                code = self.gs.grid.tiles[y][x]
                img = self.tile_images.get(code)
                if img:
                    surf.blit(img, rect.topleft)
                else:
                    info = self.gs.grid.terrain_info(x, y)
                    pygame.draw.rect(surf, info["color"], rect)

                pygame.draw.rect(surf, DARK, rect, 1)
        # after base tiles
        self.draw_decor(surf, x0, y0, x1, y1)




    def draw_decor(self, surf, x0: int, y0: int, x1: int, y1: int):
        """
        Draw visual overlays that do NOT affect gameplay.
        layer "ground" draws over tiles but under units.
        """
        if not self.decor:
            return

        for d in self.decor:
            try:
                key = str(d.get("key", "")).strip()
                layer = str(d.get("layer", "ground"))
                x = int(d.get("x", 0))
                y = int(d.get("y", 0))
                w = int(d.get("w", 1))
                h = int(d.get("h", 1))
            except Exception:
                continue

            if not key or layer != "ground":
                continue

            # quick reject if fully off the visible tile window
            if (x + w) < x0 or x >= x1 or (y + h) < y0 or y >= y1:
                continue

            img = self._get_decor_image(key, w, h)
            if not img:
                continue

            sx = x * TILE_SIZE - self.cam_x
            sy = y * TILE_SIZE - self.cam_y
            surf.blit(img, (sx, sy))

    
    def draw_message_box(self, surf):
        # Only show during attack animation/message sequencing
        if self.gs.phase not in ("attack_anim", "text"):
            return

        msg = (self.gs.message or "").strip()
        if not msg:
            return

        # --- box layout (centered) ---
        box_w = int(self.BASE_W * 0.7)
        box_h = 90
        box_x = (self.BASE_W - box_w) // 2
        box_y = (self.rows * TILE_SIZE) // 2 - box_h // 2

        # --- retro blue styling ---
        bg = (28, 48, 96)        # deep blue
        border = (200, 220, 255) # light blue/white
        shadow = (0, 0, 0)

        # shadow
        pygame.draw.rect(
            surf,
            shadow,
            (box_x + 4, box_y + 4, box_w, box_h),
            border_radius=10
        )

        # main box
        pygame.draw.rect(
            surf,
            bg,
            (box_x, box_y, box_w, box_h),
            border_radius=10
        )

        pygame.draw.rect(
            surf,
            border,
            (box_x, box_y, box_w, box_h),
            3,
            border_radius=10
        )

        # --- word wrap ---
        max_text_w = box_w - 24
        words = msg.split(" ")
        lines = []
        cur = ""
        for w in words:
            test = (cur + " " + w).strip()
            if self.font_big.size(test)[0] <= max_text_w:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)

        # render up to 2 lines
        lines = lines[:2]
        y = box_y + 16
        for line in lines:
            txt = self.font_big.render(line, True, WHITE)
            surf.blit(txt, (box_x + 16, y))
            y += 30


    def play_effect(self, name: str, tile_pos: Tuple[int, int], frame_ms: int = 50):
        """
        Start an overlay animation centered on a tile.
        """
        frames = get_effect_frames(name)
        if not frames:
            return

        tx, ty = tile_pos
        cx = tx * TILE_SIZE + TILE_SIZE // 2
        cy = ty * TILE_SIZE + TILE_SIZE // 2

        # frames are out_size x out_size (128x128)
        fw, fh = frames[0].get_size()
        anchor_px = (cx - fw // 2 - self.cam_x, cy - fh // 2 - self.cam_y)


        self.active_effects.append({
            "frames": frames,
            "start_ms": pygame.time.get_ticks(),
            "frame_ms": frame_ms,
            "anchor_px": anchor_px,
        })


    def draw_effects(self, surf):
        """
        Draw and retire active effects.
        """
        now = pygame.time.get_ticks()
        keep = []
        for e in self.active_effects:
            frames = e["frames"]
            elapsed = now - e["start_ms"]
            idx = elapsed // e["frame_ms"]

            if idx >= len(frames):
                continue  # finished

            surf.blit(frames[idx], e["anchor_px"])
            keep.append(e)

        self.active_effects = keep

    def _wrap_text(self, font, text: str, max_w: int):
        """Simple word-wrap for pygame fonts. Returns list[str]."""
        words = text.split(" ")
        lines = []
        cur = ""
        for w in words:
            test = (cur + " " + w).strip()
            if font.size(test)[0] <= max_w:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def draw_ranges(self, surf):
        def blit_tile_overlay(pos, color_rgba):
            x, y = pos
            sx = x * TILE_SIZE - self.cam_x
            sy = y * TILE_SIZE - self.cam_y

            # Don't draw if it's outside the visible viewport (top map area)
            if sx < -TILE_SIZE or sy < -TILE_SIZE or sx > self.view_w or sy > self.view_h:
                return

            overlay = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
            overlay.fill(color_rgba)
            surf.blit(overlay, (sx, sy))

        # movement (including start tile)
        if self.gs.phase == "move_select":
            for pos in self.gs.move_targets:
                blit_tile_overlay(pos, (*RANGE_MOVE, 80))

            su = self.gs.current_unit()
            if su:
                blit_tile_overlay((su.x, su.y), (*RANGE_MOVE, 80))

        # show "attack area" tint when selecting/doing an action
        if self.gs.phase in ("menu", "target_select", "item_target_select", "spell_target_select"):
            for pos in getattr(self.gs, "attack_area", []):
                blit_tile_overlay(pos, (*RANGE_MOVE, 80))

        # attackables (red tint)
        for pos in self.gs.attack_targets:
            blit_tile_overlay(pos, (*RANGE_ATK, 100))


    def toggle_explore(self):
        """Toggle explore mode (read-only map browsing) with Space."""
        if self.gs.winner:
            return

        # Enter explore only from normal movement selection (no menu/targeting)
        if self.gs.phase == "move_select":
            self.gs.explore_prev_phase = self.gs.phase
            self.gs.explore_prev_cursor = self.gs.cursor
            self.gs.explore_prev_preview = self.gs.preview_pos
            self.gs.phase = "explore"
            self.gs.inspected_unit_id = None
            self.gs.message = "Explore: arrows to move, Enter to inspect, ESC/Space to return."
            
            # ✅ allow holding arrows (delay, interval in ms)
            pygame.key.set_repeat(220, 45)
            return
            

        # Exit explore / inspect back to prior phase
        if self.gs.phase in ("explore", "inspect"):
            pygame.key.set_repeat()
            # Close inspect if open
            self.gs.inspected_unit_id = None

            prev_phase = self.gs.explore_prev_phase or "move_select"
            self.gs.phase = prev_phase

            # Restore cursor/preview to what they were when we entered explore
            if self.gs.explore_prev_cursor is not None:
                self.gs.cursor = self.gs.explore_prev_cursor
            su = self.gs.current_unit()
            if su:
                self.gs.preview_pos = (su.x, su.y)

            # Clear the saved fields
            self.gs.explore_prev_phase = None
            self.gs.explore_prev_cursor = None
            self.gs.explore_prev_preview = None

            self.gs.message = "Back to battle."
            return

    def try_open_inspect(self):
        """If cursor is on a unit, open the inspect panel."""
        self.inspect_scroll = 0
        u = self.gs.unit_at(*self.gs.cursor)
        
            # ✅ Special-case: current unit is drawn at a "ghost" tile in explore/inspect.
        # unit_at() won't find it because su.x/su.y haven't changed yet.
        if not u and self.gs.phase == "explore":
            su = self.gs.current_unit()
            ghost_pos = self.gs.explore_prev_preview  # saved when entering explore
            if su and ghost_pos is not None and self.gs.cursor == ghost_pos:
                u = su
        
        if not u:
            return
        self.gs.inspected_unit_id = u.id
        self.gs.phase = "inspect"
        #self.gs.message = f"Inspecting {u.name}. ESC to close."

    def close_inspect(self):
        """Close inspect panel and return to explore mode."""
        if self.gs.phase == "inspect":
            self.gs.inspected_unit_id = None
            self.gs.phase = "explore"
            #self.gs.message = "Explore: arrows to move, Enter to inspect, ESC/Space to return."
    
    def _draw_unit(self, surf, u, x, y):
        sx = x * TILE_SIZE - self.cam_x
        sy = y * TILE_SIZE - self.cam_y
        rect = pygame.Rect(sx, sy, TILE_SIZE, TILE_SIZE)

        drawn = False
        if getattr(u, "sprite", None):
            pair = self.char_images.get_pair(u.sprite)
            img = pair.get("map")
            if img:
                surf.blit(img, rect.topleft)
                drawn = True
        if not drawn:
            cx = rect.x + TILE_SIZE // 2
            cy = rect.y + TILE_SIZE // 2
            col = BLUE if u.team == "blue" else RED
            pygame.draw.circle(surf, col, (cx, cy), TILE_SIZE // 3)

        # HP bar
        hp_ratio = max(0, u.hp) / max(1, u.max_hp)
        bar_w = TILE_SIZE - 8
        bar_x = rect.x + 4
        bar_y = rect.y + TILE_SIZE - 12
        pygame.draw.rect(surf, BLACK, (bar_x, bar_y, bar_w, 8))
        pygame.draw.rect(surf, GREEN, (bar_x, bar_y, int(bar_w * hp_ratio), 8))


    def draw_units(self, surf):
        cu = self.gs.current_unit()
        current_id = cu.id if cu else None
        # draw others
        for u in self.gs.units:
            if not u.alive or u.id == current_id: continue
            self._draw_unit(surf, u, u.x, u.y)
        # draw current (preview follows cursor)
                # draw current (preview follows cursor in move_select; frozen at entry-tile in explore/inspect)
        if cu and cu.alive:
            draw_pos = None

            if self.gs.phase == "move_select" and self.gs.preview_pos is not None:
                draw_pos = self.gs.preview_pos

            elif self.gs.phase in ("explore", "inspect"):
                # Freeze the "current unit" draw position to whatever tile we were previewing
                # when explore started, so it doesn't snap back to its true tile visually.
                if self.gs.explore_prev_cursor is not None:
                    draw_pos = self.gs.explore_prev_cursor

            if draw_pos is None:
                draw_pos = (cu.x, cu.y)

            px, py = draw_pos
            self._draw_unit(surf, cu, px, py)

    def draw_cursor(self, surf):
        x, y = self.gs.cursor
        sx = x * TILE_SIZE - self.cam_x
        sy = y * TILE_SIZE - self.cam_y
        rect = pygame.Rect(sx, sy, TILE_SIZE, TILE_SIZE)
        pygame.draw.rect(surf, CURSOR, rect, 3)


    def draw_menu(self, surf):
        if self.gs.phase != "menu": return
        panel_w = 220
        panel_h = UI_PADDING + 34 + len(MENU_ITEMS) * ITEM_H + UI_PADDING
        panel_h = min(panel_h, self.UI_H - 20)  # optional safety clamp

        panel_x, panel_y = 10, self.ui_y + 10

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

    def draw_item_menu(self, surf):
        if self.gs.phase != "item_select":
            return

        panel_w = 260
        panel_x, panel_y = 10, self.ui_y + 10

        u = self.gs.current_unit()
        stacks = self._inventory_stacks(u)

        visible = max(1, min(len(stacks), 6))
        panel_h = 34 + UI_PADDING + visible * ITEM_H + UI_PADDING

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))

        # Header
        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))
        header = "Use which item?"
        if u:
            header = f"{u.name}: Use which item?"
        header_text = self.font_big.render(header, True, WHITE)
        surf.blit(header_text, (panel_x + 10, panel_y + 4))

        if not stacks:
            txt = self.font_big.render("(No items)", True, WHITE)
            surf.blit(txt, (panel_x + 10, panel_y + 40))
            return

        idx = self.gs.item_index % len(stacks)

        # window around selection if lots of stacks
        if len(stacks) > visible:
            top = max(0, min(idx - visible // 2, len(stacks) - visible))
            view = list(enumerate(stacks[top:top + visible], start=top))
        else:
            view = list(enumerate(stacks))

        start_y = panel_y + 34 + UI_PADDING

        for row_i, (real_i, (key, count)) in enumerate(view):
            y = start_y + row_i * ITEM_H
            selected = (real_i == idx)

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, ITEM_H)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12
                py = y + ITEM_H // 2
                pygame.draw.polygon(surf, WHITE, [(px, py), (px + 10, py - 6), (px + 10, py + 6)])

            name = get_item_name(key)
            label = f"{name}  x{count}" if count > 1 else name
            color = MENU_HILITE if selected else WHITE
            text = self.font_big.render(label, True, color)
            surf.blit(text, (panel_x + 28, y))

    def draw_spell_menu(self, surf):
        if self.gs.phase != "spell_select":
            return

        panel_w = 280
        panel_x, panel_y = 10, self.ui_y + 10

        u = self.gs.current_unit()
        spells = getattr(u, "spells", []) if u else []

        visible = max(1, min(len(spells), 6))
        panel_h = 34 + UI_PADDING + visible * ITEM_H + UI_PADDING

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))

        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))
        header = "Cast which spell?"
        if u:
            header = f"{u.name}: Cast which spell?"
        surf.blit(self.font_big.render(header, True, WHITE), (panel_x + 10, panel_y + 4))

        if not spells:
            surf.blit(self.font_big.render("(No spells)", True, WHITE), (panel_x + 10, panel_y + 40))
            return

        idx = self.gs.spell_index % len(spells)

        start_y = panel_y + 34 + UI_PADDING
        for i, key in enumerate(spells[:visible]):
            y = start_y + i * ITEM_H
            selected = (i == idx)

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, ITEM_H)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12
                py = y + ITEM_H // 2
                pygame.draw.polygon(surf, WHITE, [(px, py), (px + 10, py - 6), (px + 10, py + 6)])

            # show name only (MP cost messaging is handled in the cast step for now)
            name = get_spell_name(key)
            prof = get_spell_profile(key)
            mp_cost = int(prof.get("mp_cost", 0) or 0)

            label = f"{name}  ({mp_cost} MP)"
            color = MENU_HILITE if selected else WHITE
            surf.blit(self.font_big.render(label, True, color), (panel_x + 28, y))

    def draw_inspect_panel(self, surf):
        if self.gs.phase != "inspect" or not self.gs.inspected_unit_id:
            return
        u = self.gs.unit_by_id(self.gs.inspected_unit_id)
        if not u:
            return

        panel_x, panel_y = 10, self.ui_y + 10
        panel_w = self.BASE_W - 20
        panel_h = self.UI_H - 20

        pygame.draw.rect(surf, (20, 20, 25), (panel_x, panel_y, panel_w, panel_h))
        pygame.draw.rect(surf, (120, 120, 140), (panel_x, panel_y, panel_w, panel_h), 2)

        pad = 12
        line_h = 24
        header_h = 28

        # Header
        pygame.draw.rect(surf, (35, 35, 45), (panel_x, panel_y, panel_w, header_h))
        title = f"{u.name} ({u.class_name})"
        surf.blit(self.font_big.render(title, True, WHITE), (panel_x + pad, panel_y + 4))

        # Two columns: stats left, list right
        col_gap = 20
        left_w = int(panel_w * 0.48)
        right_x = panel_x + pad + left_w + col_gap
        right_w = panel_x + panel_w - pad - right_x

        y0 = panel_y + header_h + 6

        # --- Left: core stats ---
        left_lines = [
            f"Weapon: {get_weapon_name(u.weapon)}",
            f"LVL: {getattr(u, 'level', 1)}   EXP: {getattr(u, 'exp', 0)}",
            f"HP: {u.hp}/{u.max_hp}   MP: {u.mp}/{u.max_mp}",
            f"ATK: {u.attack}   DEF: {u.defense}",
            f"MOV: {u.move}   AGI: {u.agility}",
        ]
        y = y0
        for line in left_lines:
            surf.blit(self.font_big.render(line, True, WHITE), (panel_x + pad, y))
            y += line_h

        # --- Right: stacked items + spells ---
        inv = list(getattr(u, "inventory", []) or [])
        sp = list(getattr(u, "spells", []) or [])

        item_lines: list[str]
        spell_lines: list[str]

        if inv:
            stacks = self._stack_keys(inv)
            item_lines = self._format_stacks(stacks, "item")
        else:
            item_lines = ["None"]

        if sp:
            stacks = self._stack_keys(sp)
            spell_lines = self._format_stacks(stacks, "spell")
        else:
            spell_lines = ["None"]

        # Build a single scrollable list for the right column
        right_lines: list[str] = []
        right_lines.append("Items:")
        right_lines.extend([f"  {s}" for s in item_lines])
        right_lines.append("")  # spacer
        right_lines.append("Spells:")
        right_lines.extend([f"  {s}" for s in spell_lines])

        # Footer hint
        footer = "UP/DOWN: Scroll   ESC/Space: Close"

        # Compute visible area for right column
        visible_h = panel_y + panel_h - pad - y0 - line_h  # leave room for footer
        max_visible_lines = max(1, visible_h // line_h)

        # Clamp scroll
        max_scroll = max(0, len(right_lines) - max_visible_lines)
        self.inspect_scroll = max(0, min(self.inspect_scroll, max_scroll))

        view = right_lines[self.inspect_scroll:self.inspect_scroll + max_visible_lines]

        y = y0
        for line in view:
            surf.blit(self.font_big.render(line, True, WHITE), (right_x, y))
            y += line_h

        # Scroll indicator
        if max_scroll > 0:
            indicator = f"{self.inspect_scroll + 1}/{max_scroll + 1}"
            surf.blit(self.font.render(indicator, True, (180, 180, 200)),
                    (panel_x + panel_w - 60, panel_y + 6))

        # Footer
        surf.blit(self.font.render(footer, True, (180, 180, 200)),
                (panel_x + pad, panel_y + panel_h - pad - 16))


    
    def draw_target_select(self, surf):
        if self.gs.phase not in ("target_select", "item_target_select", "spell_target_select"):
            return
        if not self.gs.target_positions:
            return

        tx, ty = self.gs.target_positions[self.gs.target_index]
        sx = tx * TILE_SIZE - self.cam_x
        sy = ty * TILE_SIZE - self.cam_y

        # only draw if it's on screen
        if sx < -TILE_SIZE or sy < -TILE_SIZE or sx > self.view_w or sy > self.view_h:
            return

        rect = pygame.Rect(sx, sy, TILE_SIZE, TILE_SIZE)
        pygame.draw.rect(surf, YELLOW, rect, 4)


    def draw_ui_bar(self, surf):
        # UI bar occupies the bottom UI area; keep everything inside it
        bar_x = 0
        bar_y = self.ui_y
        bar_w = self.BASE_W
        bar_h = self.UI_H

        pygame.draw.rect(surf, (40, 40, 40), (bar_x, bar_y, bar_w, bar_h))

        msg = self.gs.message or ""
        if self.gs.winner:
            msg += "  |  R: Restart"

        # Don't show the bottom instructions/message while inspecting;
        # inspect will be shown as a popup instead.
        if self.gs.phase == "inspect":
            msg = ""

        pad = 10

        # If a menu panel is open on the left, draw the message to the RIGHT of it
        text_x = bar_x + pad
        if self.gs.phase == "menu":
            text_x = bar_x + 10 + 220 + 20   # panel_x + panel_w + gutter
        elif self.gs.phase == "item_select":
            text_x = bar_x + 10 + 260 + 20
        elif self.gs.phase == "spell_select":
            text_x = bar_x + 10 + 280 + 20

        max_w = max(50, bar_w - text_x - pad)
        lines = self._wrap_text(self.font_big, msg, max_w)[:2]

        u = self.gs.current_unit()
        if u:
            hp_line = f"HP {u.hp}/{u.max_hp}"
            mp_line = f"MP {getattr(u, 'mp', 0)}/{getattr(u, 'max_mp', 0)}"
            name_line = f"{u.name} ({u.class_name})"

            name_surf = self.font_big.render(name_line, True, WHITE)
            stats_surf = self.font_big.render(f"{hp_line}   {mp_line}", True, WHITE)

            status_w = max(name_surf.get_width(), stats_surf.get_width())
            status_h = name_surf.get_height() + stats_surf.get_height() + 4

            sx = bar_x + bar_w - status_w - pad
            sy = bar_y + pad

            surf.blit(name_surf, (sx, sy))
            surf.blit(stats_surf, (sx, sy + name_surf.get_height() + 4))

        y = bar_y + 10
        for line in lines:
            surf.blit(self.font_big.render(line, True, WHITE), (text_x, y))
            y += self.font_big.get_height() + 6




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
        
        if self.gs.phase in ("explore", "inspect"):
            # Free cursor movement in explore/inspect
            self.gs.cursor = (nx, ny)
            return
        
        if self.gs.phase == "move_select":
            if (nx, ny) in self._valid_move_set():
                self.gs.cursor = (nx, ny)
                self.gs.preview_pos = (nx, ny)
        else:
            # menu uses up/down, target-select uses left/right
            self.update_camera_to_cursor()
            pass

    def handle_enter(self):
        if self.gs.winner:
            return

        if self.gs.phase == "explore":
            self.try_open_inspect()
            return

        if self.gs.phase == "inspect":
            # Enter does nothing while inspecting (keeps it simple)
            return

        if self.gs.phase == "move_select":
            do_move_or_open_menu(self.gs)
        elif self.gs.phase == "menu":
            menu_confirm(self.gs)
        elif self.gs.phase == "item_select":
            su = self.gs.current_unit()
            stacks = self._inventory_stacks(su)
            if not su or not stacks:
                self.gs.message = "No items."
                self.gs.phase = "menu"
                return

            item_key = stacks[self.gs.item_index % len(stacks)][0]
            self.gs.item_key = item_key

            targets = compute_item_targets(self.gs, su, item_key)
            if not targets:
                self.gs.message = "No valid target."
                self.gs.item_key = None
                self.gs.phase = "menu"
                return

            self.gs.phase = "item_target_select"
            self.gs.target_positions = targets
            self.gs.target_index = 0
            self.gs.message = f"{get_item_name(item_key)}: Enter to use. ESC to cancel."

        elif self.gs.phase == "spell_select":
            su = self.gs.current_unit()
            spells = getattr(su, "spells", []) if su else []
            if not su or not spells:
                self.gs.message = "No spells."
                self.gs.phase = "menu"
                return

            spell_key = spells[self.gs.spell_index % len(spells)]
            prof = get_spell_profile(spell_key)
            mp_cost = int(prof.get("mp_cost", 0) or 0)
            if su.mp < mp_cost:
                self.gs.message = "Not enough MP."
                self.gs.spell_key = None
                self.gs.phase = "menu"
                return
            self.gs.spell_key = spell_key

            targets = compute_spell_targets(self.gs, su, spell_key)
            self.gs.attack_area = compute_spell_area(self.gs, su, spell_key)
            self.gs.attack_targets = targets
            if not targets:
                self.gs.message = "No valid target."
                self.gs.spell_key = None
                self.gs.phase = "menu"
                return

            self.gs.phase = "spell_target_select"
            self.gs.target_positions = targets
            self.gs.target_index = 0
            self.gs.message = f"{get_spell_name(spell_key)}: Enter to cast. ESC to cancel."


        elif self.gs.phase == "target_select":
            su = self.gs.current_unit()
            if not su or not self.gs.target_positions:
                return
            tx, ty = self.gs.target_positions[self.gs.target_index]
            self.start_attack_sequence(su, (tx, ty))

        elif self.gs.phase == "item_target_select":
            su = self.gs.current_unit()
            if not su or not self.gs.target_positions or not self.gs.item_key:
                return
            tx, ty = self.gs.target_positions[self.gs.target_index]
            self.start_item_sequence(su, (tx, ty), self.gs.item_key)
        
        elif self.gs.phase == "spell_target_select":
            su = self.gs.current_unit()
            if not su or not self.gs.target_positions or not self.gs.spell_key:
                return
            tx, ty = self.gs.target_positions[self.gs.target_index]
            self.start_spell_sequence(su, (tx, ty), self.gs.spell_key)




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
                    win_w, win_h = self.window.get_size()

                    self.BASE_W = win_w
                    self.BASE_H = win_h
                    self.canvas = pygame.Surface((self.BASE_W, self.BASE_H))

                    self.view_w = self.BASE_W
                    self.view_h = self.BASE_H - self.UI_H
                    self.ui_y = self.view_h


                elif event.type == pygame.KEYDOWN:
                    # Don't accept input during these animations
                    if self.gs.phase in ("ai_moving", "ai_pause", "attack_anim"):
                        continue

                    # --- Save/Load (kid-friendly hotkeys) ---
                    mods = pygame.key.get_mods()
                    if event.key == pygame.K_p and (mods & pygame.KMOD_CTRL) and (mods & pygame.KMOD_SHIFT):
                        # refresh list in case a new save appeared
                        self.profiles = list_profiles()

                        # Ensure there's always *some* profile string
                        if not self.profiles:
                            self.profile = "default"
                            self.gs.message = "Profile: default (new)"
                            continue

                        # If current profile isn't in list, snap to first; else advance
                        if self.profile not in self.profiles:
                            self.profile = self.profiles[0]
                        else:
                            i = self.profiles.index(self.profile)
                            self.profile = self.profiles[(i + 1) % len(self.profiles)]

                        # Try loading the selected profile's battle snapshot immediately
                        try:
                            _, snap = load_profile(self.profile)
                            if snap:
                                loaded_map, loaded_gs = snap
                                self.apply_loaded_snapshot(loaded_map, loaded_gs)
                                self.gs.message = f"Loaded ({self.profile})."
                            else:
                                self.gs.message = f"Profile: {self.profile} (no battle in progress)"
                        except FileNotFoundError:
                            self.gs.message = f"Profile: {self.profile} (new)"
                        except Exception as e:
                            self.gs.message = f"Profile switch failed: {e}"

                        continue


                    if event.key == pygame.K_s:
                        try:
                            save_profile(self.profile, self.gs, self.map_name)
                            self.gs.message = f"Saved ({self.profile})."
                        except Exception as e:
                            self.gs.message = f"Save failed: {e}"
                        continue

                    # Load 
                    if event.key == pygame.K_l:
                        try:
                            _, snap = load_profile(self.profile)
                            if not snap:
                                self.gs.message = f"No battle in progress for {self.profile}."
                                continue
                            loaded_map, loaded_gs = snap
                            self.map_name = loaded_map
                            self.gs = loaded_gs
                            # reload decor etc (your existing code)
                            self.gs.message = f"Loaded ({self.profile})."
                        except FileNotFoundError:
                            self.gs.message = f"No save for {self.profile}."
                        except Exception as e:
                            self.gs.message = f"Load failed: {e}"
                        continue

                        
                    # Restart (dev)
                    if event.key == pygame.K_r:
                        self.gs = start_battle(self.map_name)
                        # reload decor for the map
                        self.map_data = self._load_map_json(self.map_name)
                        self.decor = self.map_data.get("decor", []) or []
                        self._decor_scaled_cache.clear()

                        self.cols, self.rows = self.gs.grid.w, self.gs.grid.h
                        su = self.gs.current_unit()
                        if su:
                            self.gs.move_targets = compute_move_range(self.gs, su)
                            self.gs.attack_targets = compute_attack_range(self.gs, su)
                            self.gs.preview_pos = (su.x, su.y)
                            self.gs.cursor = (su.x, su.y)
                        continue

                    
                    if self.gs.winner == "blue" and event.key == pygame.K_n:
                        self.continue_to_next_battle()
                        continue

                    if self.gs.winner:
                        continue

                    # ✅ Intro / text screens: consume ALL keys here
                    if self.gs.phase == "text":
                        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            self.text_index += 1
                            if self.text_index >= len(self.text_pages):
                                self.gs.phase = "move_select"
                                self.gs.message = "Move: choose a tile, Enter to confirm."
                                # Optional: snap cursor/preview to current unit
                                su = self.gs.current_unit()
                                if su:
                                    self.gs.cursor = (su.x, su.y)
                                    self.gs.preview_pos = (su.x, su.y)
                            else:
                                self.gs.message = self.text_pages[self.text_index]

                        elif event.key == pygame.K_ESCAPE:
                            # skip intro
                            self.gs.phase = "move_select"
                            self.gs.message = "Move: choose a tile, Enter to confirm."
                            su = self.gs.current_unit()
                            if su:
                                self.gs.cursor = (su.x, su.y)
                                self.gs.preview_pos = (su.x, su.y)

                        # IMPORTANT: do NOT return; just consume this keypress
                        continue

                    # --- Inspect scrolling ---
                    if self.gs.phase == "inspect":
                        if event.key == pygame.K_UP:
                            self.inspect_scroll = max(0, self.inspect_scroll - 1)
                            continue
                        if event.key == pygame.K_DOWN:
                            self.inspect_scroll += 1
                            continue
                        self.close_inspect()
                        continue

                    # --- Global cancels for Explore / Inspect ---
                    if event.key == pygame.K_ESCAPE:
                        if self.gs.phase == "inspect":
                            self.close_inspect()
                            continue
                        if self.gs.phase == "explore":
                            self.toggle_explore()
                            continue

                    # --- Target selection ---
                    if self.gs.phase in ("target_select", "item_target_select", "spell_target_select"):
                        if event.key == pygame.K_LEFT and self.gs.target_positions:
                            self.gs.target_index = (self.gs.target_index - 1) % len(self.gs.target_positions)
                        elif event.key == pygame.K_RIGHT and self.gs.target_positions:
                            self.gs.target_index = (self.gs.target_index + 1) % len(self.gs.target_positions)
                        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            self.handle_enter()
                        elif event.key == pygame.K_ESCAPE:
                            if self.gs.phase == "item_target_select":
                                cancel_item_to_menu(self.gs)
                            elif self.gs.phase == "spell_target_select":
                                cancel_spell_to_menu(self.gs)
                            else:
                                cancel_to_menu(self.gs)
                        continue

                    # --- Normal movement/menu input ---
                    if event.key == pygame.K_LEFT:
                        self.move_cursor(-1, 0)
                    elif event.key == pygame.K_RIGHT:
                        self.move_cursor(1, 0)
                    elif event.key == pygame.K_UP:
                        if self.gs.phase == "menu":
                            self.gs.menu_index = (self.gs.menu_index - 1) % len(MENU_ITEMS)
                        elif self.gs.phase == "item_select":
                            su = self.gs.current_unit()
                            stacks = self._inventory_stacks(su)
                            if stacks:
                                self.gs.item_index = (self.gs.item_index - 1) % len(stacks)
                        elif self.gs.phase == "spell_select":
                            su = self.gs.current_unit()
                            spells = getattr(su, "spells", []) if su else []
                            if spells:
                                self.gs.spell_index = (self.gs.spell_index - 1) % len(spells)
                        else:
                            self.move_cursor(0, -1)
                    elif event.key == pygame.K_DOWN:
                        if self.gs.phase == "menu":
                            self.gs.menu_index = (self.gs.menu_index + 1) % len(MENU_ITEMS)
                        elif self.gs.phase == "item_select":
                            su = self.gs.current_unit()
                            stacks = self._inventory_stacks(su)
                            if stacks:
                                self.gs.item_index = (self.gs.item_index + 1) % len(stacks)
                        elif self.gs.phase == "spell_select":
                            su = self.gs.current_unit()
                            spells = getattr(su, "spells", []) if su else []
                            if spells:
                                self.gs.spell_index = (self.gs.spell_index + 1) % len(spells)
                        else:
                            self.move_cursor(0, 1)

                    elif event.key == pygame.K_ESCAPE:
                        if self.gs.phase == "item_select":
                            self.gs.phase = "menu"
                            self.gs.message = "Choose: Stay / Attack / Item / Magic"
                        elif self.gs.phase == "spell_select":
                            self.gs.phase = "menu"
                            self.gs.message = "Choose: Stay / Attack / Item / Magic"
                        elif self.gs.phase == "menu":
                            cancel_menu_to_move(self.gs)

                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        self.handle_enter()
                    elif event.key == pygame.K_SPACE:
                        self.toggle_explore()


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

            # AI start/tick
            su = self.gs.current_unit()
            if su and not self.gs.winner:
                if su.team == "red" and self.gs.phase == "move_select":
                    self.start_ai_turn()
                if self.gs.phase in ("ai_moving", "ai_pause"):
                    self.tick_ai()

            # --- attack sequencing ---
            if self.gs.phase == "attack_anim":
                self.tick_attack_sequence()


            # refresh ranges each new turn / after moves
            su = self.gs.current_unit()
            if su and not self.gs.winner:
                if su.team == "red" and self.gs.phase == "move_select":
                    # Don't let AI run while player is exploring/inspecting
                    if self.gs.phase not in ("explore", "inspect"):
                        ai_plan_turn(self.gs)

            if su and self.gs.phase == "move_select":
                # IMPORTANT: Don't recompute move range just because attack range is empty.
                if not self.gs.move_targets:
                    self.gs.move_targets = compute_move_range(self.gs, su)
                if not self.gs.attack_targets:
                    self.gs.attack_targets = compute_attack_range(self.gs, su)

                if self.gs.preview_pos is None:
                    self.gs.preview_pos = (su.x, su.y)
                    self.gs.cursor = (su.x, su.y)
                if self.gs.preview_pos != self.gs.cursor:
                    self.gs.preview_pos = self.gs.cursor

            self.update_camera_to_cursor()

            # draw on canvas
            self.canvas.fill((25,25,25))
            self.draw_grid(self.canvas)
            self.draw_ranges(self.canvas)
            self.draw_units(self.canvas)
            self.draw_effects(self.canvas)
            self.draw_cursor(self.canvas)
            self.draw_target_select(self.canvas)
            self.draw_ui_bar(self.canvas)
            self.draw_inspect_panel(self.canvas)
            self.draw_menu(self.canvas)
            self.draw_item_menu(self.canvas)
            self.draw_spell_menu(self.canvas)
            self.draw_message_box(self.canvas)


            # scale to window
            win_w, win_h = self.window.get_size()
            scaled = pygame.transform.smoothscale(self.canvas, (win_w, win_h))
            self.window.blit(scaled, (0, 0))
            pygame.display.flip()
