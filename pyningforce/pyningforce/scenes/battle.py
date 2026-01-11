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
    perform_attack, end_unit_action, Grid, TERRAIN,
    apply_item_effect, get_item_name, cancel_item_to_menu, compute_item_targets,
    compute_spell_targets, apply_spell_effect, get_spell_name, cancel_spell_to_menu,
    get_spell_profile,
    item_action_confirm, cancel_item_action_to_menu, cancel_item_to_action,
    equip_weapon_confirm, item_select_give_confirm, give_item_confirm,
    item_select_drop_confirm
)
from ..engine.saveio import save_profile, load_profile, list_profiles

from ..render.assets import load_tile_images, load_character_images
from ..engine.actions import ai_plan_turn, a_star
from ..render.effects import get_frames as get_effect_frames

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
HIGHLIGHT = (255, 200, 100)
TEXT_COLOR = (220, 220, 220)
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

        # Reuse existing window instead of creating new one
        self.window = pygame.display.get_surface()
        if not self.window:
            # Fallback if no window exists
            WIN_W, WIN_H = 1024, 768
            self.window = pygame.display.set_mode((WIN_W, WIN_H), pygame.RESIZABLE)
        pygame.display.set_caption("PyningForce - Battle")
        self.clock = pygame.time.Clock()

        # Treat BASE_* as the "canvas" size we draw into (and later scale, for now)
        WIN_W, WIN_H = self.window.get_size()
        self.BASE_W = WIN_W
        self.BASE_H = WIN_H

        # Viewport = top portion of window (map view area)
        self.view_w = self.BASE_W
        self.view_h = self.BASE_H - self.UI_H
        self.ui_y = self.view_h  # UI starts here

        # Camera in pixels (top-left of viewport in map pixels)
        self.cam_x = 0
        self.cam_y = 0

        # Smooth camera scrolling
        self.cam_target_x = 0
        self.cam_target_y = 0
        self.camera_scrolling = False

        # Smooth cursor animation
        self.cursor_anim_x = 0.0
        self.cursor_anim_y = 0.0
        self.cursor_animating = False
        self.prev_unit_id = None  # Track previous unit to detect turn changes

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
            # Initialize cursor animation position (no animation at start)
            self.cursor_anim_x = float(su.x)
            self.cursor_anim_y = float(su.y)
            self.cursor_animating = False
            self.prev_unit_id = su.id  # Track starting unit
            # Initialize camera instantly (no smooth scroll at start)
            self.update_camera_to_cursor(smooth=False)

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

        # --- Sleep/status message timing ---
        self.sleep_message_until_ms = 0  # Timer for sleep message display

    def continue_to_next_battle(self):
        # Reset victory flag
        if hasattr(self, '_victory_handled'):
            delattr(self, '_victory_handled')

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

    def _handle_defeat(self):
        """
        Auto-save on defeat with revived blue units.
        Preserves all progression (levels, EXP, items, spells).
        """
        from ..engine.saveio import save_profile, load_profile
        from ..engine.state import GameState, Grid

        # Get all blue units (dead or alive)
        blue_units = [u for u in self.gs.units if u.team == "blue"]

        # Revive and heal all
        for u in blue_units:
            u.alive = True
            u.hp = u.max_hp
            u.mp = u.max_mp

        # Load existing campaign to preserve progress
        try:
            _, campaign, _ = load_profile(self.profile)
        except:
            campaign = {"chapter0_index": 0}

        # Create minimal GameState for roster save
        temp_gs = GameState(
            grid=Grid(w=10, h=10, tiles=[]),  # Dummy grid
            units=blue_units,
            turn_queue=[],
            phase="deploy",
            winner=None
        )

        # Save roster WITHOUT battle snapshot
        save_profile(self.profile, temp_gs, self.map_name, campaign=campaign, save_snapshot=False)

        self.gs.message = "Force defeated but saved! (R to retry with your team, L to load save)"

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
            # Snap camera instantly when loading
            self.update_camera_to_cursor(smooth=False)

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
        - equipped weapon fx if weapon equipped
        - else character fx
        - fallback slash
        """
        if not attacker:
            return "slash"

        # Check equipped weapon FX first
        wkey = getattr(attacker, "equipped_weapon", None)
        if isinstance(wkey, str) and wkey.strip():
            prof = get_item_profile(wkey)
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
        if not plan or plan.get("action") == "none":
            return False

        # Store the plan for tick_ai to execute
        self.ai_plan = plan

        # For spell/attack/move actions, check if we need to move first
        dest = plan.get("move_to")
        if dest is None:
            dest = (su.x, su.y)  # Stay in current position
        self.ai_targets = plan.get("targets", [])

        # Build a path (includes start); if dest==start, path will be [start]
        path = a_star(self.gs.grid, su, (su.x, su.y), dest)
        self.ai_path = path if path else [(su.x, su.y)]

        self.gs.phase = "ai_moving"
        self.ai_next_step_ms = pygame.time.get_ticks() + self.ai_step_delay

        # Log message based on action type
        if plan.get("action") == "spell":
            self.gs.log(f"{su.name} is preparing to cast...")
        else:
            self.gs.log(f"{su.name} is thinking...")
        return True
    
    def tick_ai(self):
        from ..engine.actions import end_unit_action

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

            # Check if we have a spell action to execute
            if hasattr(self, 'ai_plan') and self.ai_plan.get("action") == "spell":
                # Check if unit can still cast (not dispelled)
                if not su.can_cast_spells():
                    self.gs.log(f"{su.name} is dispelled and cannot cast!")
                    end_unit_action(self.gs)
                    return

                spell_family = self.ai_plan["spell_family"]
                spell_level = self.ai_plan["spell_level"]
                target_id = self.ai_plan["target_id"]

                target_unit = self.gs.unit_by_id(target_id)
                if target_unit:
                    # Set spell state for the sequence
                    self.gs.spell_family = spell_family
                    self.gs.spell_level = spell_level

                    # Start spell sequence
                    self.start_spell_sequence(su, (target_unit.x, target_unit.y), spell_family)
                    return
                else:
                    # Target no longer valid, end turn
                    self.gs.log(f"{su.name} waits.")
                    end_unit_action(self.gs)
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
        3) "B takes X damage." OR "A's attack missed!"
        4) pause
        5) "A gains X EXP" (based on level difference)
        6) "B is exhausted!" (if dead) + end turn
        """
        tx, ty = target_pos
        tgt = self.gs.unit_at(tx, ty)
        if not tgt or not tgt.alive:
            self.gs.log("Target invalid.")
            # If this came from player targeting, go back to menu
            if self.gs.phase == "target_select":
                cancel_to_menu(self.gs)
            return

        # Calculate hit chance based on agility difference
        import random
        attacker_agi = attacker.get_effective_stat("agility")
        tgt_agi = tgt.get_effective_stat("agility")
        agility_diff = attacker_agi - tgt_agi

        if agility_diff >= 5:
            hit_chance = 0.98  # Attacker much faster
        elif agility_diff >= -5:
            hit_chance = 0.95  # Within 5 agility
        elif agility_diff >= -10:
            hit_chance = 0.85  # Defender 5-10 faster
        else:
            hit_chance = 0.75  # Defender 10+ faster

        # Roll for hit
        hit_roll = random.random()
        hit_success = (hit_roll < hit_chance)

        # Calculate damage if hit succeeds (using effective stats)
        if hit_success:
            atk_power = attacker.get_effective_stat("attack")
            def_power = tgt.get_effective_stat("defense")
            base = atk_power - def_power
            dmg = max(1, base)  # Minimum 1 damage on hit
        else:
            dmg = 0  # Miss

        # Track miss state across steps
        miss_occurred = (dmg == 0)

        def step1():
            self.gs.log(f"{attacker.name} attacks {tgt.name}!")

        def step_fx():
            fx = self.fx_for_attack(attacker)

            self.gs.message = ""
            self.play_effect(self.fx_for_attack(attacker), (tx, ty))


        def step2():
            nonlocal miss_occurred
            if dmg <= 0:
                miss_occurred = True
                self.gs.log(f"{attacker.name}'s attack missed!")
            else:
                miss_occurred = False
                tgt.hp -= dmg
                self.gs.log(f"{tgt.name} takes {dmg} damage.")

        def step3_exp():
            # Award miss EXP immediately if missed
            if attacker.team == "blue" and tgt.team != attacker.team and miss_occurred:
                from ..engine.leveling import calculate_combat_exp, grant_exp
                exp_amount = calculate_combat_exp(attacker.level, tgt.level, damage=0, is_kill=False)
                gained, leveled_msgs = grant_exp(attacker, exp_amount)
                if gained:
                    self.gs.log(f"{attacker.name} gains {gained} EXP.")
                for m in leveled_msgs:
                    self.gs.log(m)



        def step_exhausted_if_dead():
            # Only show this message if the target died
            if tgt.hp <= 0 and tgt.alive:
                tgt.alive = False
                self.gs.log(f"{tgt.name} is exhausted!")

                # Single EXP award for kill
                if attacker.team == "blue" and tgt.team != attacker.team:
                    from ..engine.leveling import calculate_combat_exp, grant_exp
                    exp_amount = calculate_combat_exp(attacker.level, tgt.level, damage=dmg, is_kill=True)
                    gained, leveled_msgs = grant_exp(attacker, exp_amount)
                    if gained:
                        self.gs.log(f"{attacker.name} gains {gained} EXP.")
                    for m in leveled_msgs:
                        self.gs.log(m)
            else:
                # Target survived - award hit EXP if not a miss
                if attacker.team == "blue" and tgt.team != attacker.team and not miss_occurred:
                    from ..engine.leveling import calculate_combat_exp, grant_exp
                    exp_amount = calculate_combat_exp(attacker.level, tgt.level, damage=dmg, is_kill=False)
                    gained, leveled_msgs = grant_exp(attacker, exp_amount)
                    if gained:
                        self.gs.log(f"{attacker.name} gains {gained} EXP.")
                    for m in leveled_msgs:
                        self.gs.log(m)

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

        # Use hierarchical spell system
        from ..engine.magic import get_spell_level_profile
        spell_family = self.gs.spell_family or spell_key  # Fallback to spell_key for backward compatibility
        spell_level = self.gs.spell_level or 1

        prof = get_spell_level_profile(spell_family, spell_level)
        spell_name = prof.get("name", spell_family)

        # Capture spell result for EXP calculation
        spell_result = {}

        def step1():
            self.gs.log(f"{caster.name} casts {spell_name} Level {spell_level} on {tgt.name}!")

        def step_fx():
            # Hide the message box for the FX beat
            self.gs.message = ""
            fx_key = prof.get("fx", "")
            if fx_key:
                self.play_effect(fx_key, (tx, ty))

        def step2():
            nonlocal spell_result
            res = apply_spell_effect(self.gs, caster.id, tgt.id, spell_family, spell_level)
            spell_result = res  # Capture for step3_exp

            if not res.get("ok", True):
                self.gs.log(res.get("reason", "Spell failed."))
                return

            # Handle AoE results - create individual message steps
            affected = res.get("affected", [])
            if not affected:
                self.gs.log("Nothing happens.")
                return

            # Create message steps for each affected unit (0.5s each)
            message_steps = []
            for result in affected:
                unit = self.gs.unit_by_id(result["unit_id"])
                if not unit:
                    continue

                msg = None
                if result["kind"] == "heal":
                    amt = result.get("amount", 0)
                    if amt > 0:
                        msg = f"{unit.name} recovers {amt} HP!"
                    else:
                        msg = f"{unit.name} is already at full HP."

                elif result["kind"] == "damage":
                    amt = result.get("amount", 0)
                    msg = f"{unit.name} takes {amt} damage!"

                elif result["kind"] in ["stat_buff", "stat_debuff"]:
                    stat = result.get("stat", "attack")
                    amount = result.get("amount", 0)
                    sign = "+" if amount > 0 else ""
                    msg = f"{unit.name}'s {stat.upper()} {sign}{amount}!"

                elif result["kind"] == "status":
                    status_type = result.get("status", "poison")
                    msg = f"{unit.name} is {status_type}ed!"

                elif result["kind"] == "detox":
                    if result.get("removed", 0) > 0:
                        msg = f"{unit.name} is cured!"

                if msg:
                    # Create a step function for this message
                    def make_msg_step(message):
                        def msg_step():
                            self.gs.log(message)
                        return msg_step
                    message_steps.append((make_msg_step(msg), 500))  # 500ms = 0.5s per message

            # Insert message steps at the front of attack_steps
            # This will make them execute before step3_exp
            for msg_step in reversed(message_steps):
                self.attack_steps.insert(0, msg_step)

        def step3_exp():
            # Award EXP for magic use (blue team only)
            if caster.team == "blue" and spell_result.get("ok", True):
                kind = spell_result.get("kind")
                affected = spell_result.get("affected", [])

                # Calculate total EXP based on all affected units
                total_exp = 0

                if kind == "heal":
                    from ..engine.leveling import calculate_heal_exp
                    # Award EXP for healing (sum of all healed HP, capped at 50)
                    total_healed = 0
                    for result in affected:
                        if result.get("kind") == "heal":
                            amt = result.get("amount", 0)
                            if amt > 0:
                                total_healed += amt
                    if total_healed > 0:
                        # Calculate EXP from total healing, cap at 50
                        total_exp = min(50, calculate_heal_exp(total_healed))

                elif kind == "damage":
                    from ..engine.leveling import calculate_combat_exp
                    # Award EXP for damage - prioritize kills, then damage
                    # For AoE: Find best EXP outcome, cap at 50
                    exp_candidates = []
                    for result in affected:
                        if result.get("kind") == "damage":
                            unit = self.gs.unit_by_id(result["unit_id"])
                            if unit and unit.team != caster.team:
                                amt = result.get("amount", 0)
                                is_kill = (unit.hp <= 0)
                                exp = calculate_combat_exp(caster.level, unit.level, damage=amt, is_kill=is_kill)
                                exp_candidates.append(exp)

                    # Take highest individual EXP (usually a kill), plus bonus for additional targets
                    if exp_candidates:
                        exp_candidates.sort(reverse=True)
                        total_exp = exp_candidates[0]  # Best outcome (usually a kill = ~48 EXP)

                        # Add small bonus for hitting multiple targets (diminishing returns)
                        for i, exp in enumerate(exp_candidates[1:], start=1):
                            bonus = min(exp // (i + 1), 5)  # Max +5 per additional target
                            total_exp += bonus

                        # Cap at 50 EXP total per turn
                        total_exp = min(50, total_exp)

                elif kind in ("stat_buff", "stat_debuff"):
                    # Buff/debuff spells: 20 EXP base + 3 per additional target (max 50)
                    num_affected = len(affected)
                    if num_affected > 0:
                        total_exp = min(50, 20 + (num_affected - 1) * 3)

                elif kind == "status":
                    # Status spells (poison, sleep, dispel): 25 EXP base + 3 per additional target (max 50)
                    num_affected = len(affected)
                    if num_affected > 0:
                        total_exp = min(50, 25 + (num_affected - 1) * 3)

                elif kind == "detox":
                    # Detox: 15 EXP base (similar to minor healing)
                    num_affected = len([r for r in affected if r.get("removed", 0) > 0])
                    if num_affected > 0:
                        total_exp = min(50, 15 + (num_affected - 1) * 3)

                # Grant total EXP
                if total_exp > 0:
                    from ..engine.leveling import grant_exp
                    gained, leveled_msgs = grant_exp(caster, total_exp)
                    if gained:
                        self.gs.log(f"{caster.name} gains {gained} EXP.")
                    for m in leveled_msgs:
                        self.gs.log(m)

        def step_exhausted_if_dead():
            # Check all affected units for death (in case of AoE)
            affected = spell_result.get("affected", [])
            for result in affected:
                unit = self.gs.unit_by_id(result["unit_id"])
                if unit and unit.hp <= 0 and unit.alive:
                    unit.alive = False
                    self.gs.log(f"{unit.name} is exhausted!")

        def step_end():
            self.gs.spell_key = None
            end_unit_action(self.gs)

        # 10 frames * 50ms = ~500ms. Use 520ms for a little breathing room.
        fx_delay_ms = 520

        self.attack_steps = [
            (step1, self.attack_step_delay),
            (step_fx, fx_delay_ms),
            (step2, self.attack_step_delay),
            (step3_exp, self.attack_step_delay),  # <-- NEW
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
    def update_camera_to_cursor(self, margin_tiles: int = 2, smooth: bool = True, center: bool = False):
        """
        Update camera to follow cursor.

        Args:
            margin_tiles: Margin from edges (used if not centering)
            smooth: If True, smooth scroll animation
            center: If True, always center cursor in viewport
        """
        cx, cy = self.gs.cursor

        cur_px_x = cx * TILE_SIZE + TILE_SIZE // 2
        cur_px_y = cy * TILE_SIZE + TILE_SIZE // 2

        if center:
            # Center the cursor in viewport
            target_cam_x = cur_px_x - (self.view_w // 2)
            target_cam_y = cur_px_y - (self.view_h // 2)
        else:
            # Existing margin-based logic
            margin = margin_tiles * TILE_SIZE

            # Calculate target camera position
            target_cam_x = self.cam_x
            target_cam_y = self.cam_y

            # Desired cursor bounds inside viewport
            left = self.cam_x + margin
            right = self.cam_x + self.view_w - margin
            top = self.cam_y + margin
            bottom = self.cam_y + self.view_h - margin

            if cur_px_x < left:
                target_cam_x = cur_px_x - margin
            elif cur_px_x > right:
                target_cam_x = cur_px_x - (self.view_w - margin)

            if cur_px_y < top:
                target_cam_y = cur_px_y - margin
            elif cur_px_y > bottom:
                target_cam_y = cur_px_y - (self.view_h - margin)

        # Clamp target camera to map bounds
        map_w_px = self.cols * TILE_SIZE
        map_h_px = self.rows * TILE_SIZE
        target_cam_x = max(0, min(target_cam_x, map_w_px - self.view_w))
        target_cam_y = max(0, min(target_cam_y, map_h_px - self.view_h))

        if smooth:
            # Start smooth scrolling if camera needs to move
            if abs(target_cam_x - self.cam_x) > 1 or abs(target_cam_y - self.cam_y) > 1:
                self.cam_target_x = target_cam_x
                self.cam_target_y = target_cam_y
                self.camera_scrolling = True
            else:
                # Already at target, no scrolling needed
                self.cam_x = target_cam_x
                self.cam_y = target_cam_y
                self.camera_scrolling = False
        else:
            # Instant snap
            self.cam_x = target_cam_x
            self.cam_y = target_cam_y
            self.camera_scrolling = False

    def tick_camera_scroll(self):
        """Smoothly interpolate camera position toward target."""
        if not self.camera_scrolling:
            return

        # Fast lerp - takes about 10-15 frames to reach target (166-250ms at 60fps)
        scroll_speed = 0.25  # Higher = faster (0.25 = reaches 95% in ~12 frames)

        dx = self.cam_target_x - self.cam_x
        dy = self.cam_target_y - self.cam_y

        # Apply interpolation
        self.cam_x += dx * scroll_speed
        self.cam_y += dy * scroll_speed

        # Stop scrolling when very close to target
        if abs(dx) < 1 and abs(dy) < 1:
            self.cam_x = self.cam_target_x
            self.cam_y = self.cam_target_y
            self.camera_scrolling = False

    def start_cursor_animation(self, from_pos: Tuple[int, int], to_pos: Tuple[int, int]):
        """Start animating the cursor from one position to another."""
        self.cursor_anim_x = float(from_pos[0])
        self.cursor_anim_y = float(from_pos[1])
        self.cursor_animating = True

    def tick_cursor_animation(self):
        """Smoothly interpolate cursor position toward target."""
        if not self.cursor_animating:
            return

        target_x = float(self.gs.cursor[0])
        target_y = float(self.gs.cursor[1])

        # Fast lerp - same speed as camera
        anim_speed = 0.25

        dx = target_x - self.cursor_anim_x
        dy = target_y - self.cursor_anim_y

        # Apply interpolation
        self.cursor_anim_x += dx * anim_speed
        self.cursor_anim_y += dy * anim_speed

        # Stop animating when very close to target
        if abs(dx) < 0.05 and abs(dy) < 0.05:
            self.cursor_anim_x = target_x
            self.cursor_anim_y = target_y
            self.cursor_animating = False

    def draw_grid(self, surf):
        x0 = max(0, int(self.cam_x) // TILE_SIZE)
        y0 = max(0, int(self.cam_y) // TILE_SIZE)
        x1 = min(self.cols, x0 + self.view_w // TILE_SIZE + 2)
        y1 = min(self.rows, y0 + self.view_h // TILE_SIZE + 2)

        for x in range(x0, x1):
            for y in range(y0, y1):
                sx = x * TILE_SIZE - int(self.cam_x)
                sy = y * TILE_SIZE - int(self.cam_y)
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

            sx = x * TILE_SIZE - int(self.cam_x)
            sy = y * TILE_SIZE - int(self.cam_y)
            surf.blit(img, (sx, sy))

    
    def draw_message_box(self, surf):
        # Only show during attack animation/message sequencing
        if self.gs.phase not in ("attack_anim", "text", "sleep_pause", "poison_damage"):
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

    def draw_current_turn_indicator(self, surf):
        """Draw current turn indicator in top-left corner."""
        su = self.gs.current_unit()
        # Show for both allies and enemies during their turn
        if not su or self.gs.winner:
            return
        # Only show during active phases (not during explore/inspect/text/attack_anim)
        if self.gs.phase not in ("move_select", "menu", "target_select", "item_select", "spell_select", "item_target_select", "spell_target_select", "ai_moving", "ai_pause"):
            return

        # Box dimensions
        box_w = 240
        box_h = 90
        box_x = 10
        box_y = 10

        # Deep blue styling (same as message box)
        bg = (28, 48, 96)
        border = (200, 220, 255)
        shadow = (0, 0, 0)

        # Draw shadow, then box with border
        pygame.draw.rect(surf, shadow, (box_x + 4, box_y + 4, box_w, box_h), border_radius=10)
        pygame.draw.rect(surf, bg, (box_x, box_y, box_w, box_h), border_radius=10)
        pygame.draw.rect(surf, border, (box_x, box_y, box_w, box_h), 3, border_radius=10)

        # Text starting position
        text_x = box_x + 12
        text_y = box_y + 10
        line_h = 24

        # Row 1: Name Class Level (for player) or just Name (for enemies)
        if su.team == "blue":
            row1 = f"{su.name}  {su.class_name}  Lv{su.level}"
        else:
            row1 = su.name

        text_surf = self.font_big.render(row1, True, WHITE)
        surf.blit(text_surf, (text_x, text_y))

        # Row 2: HP Bar + Text
        text_y += line_h
        hp_text = f"HP {su.hp}/{su.max_hp}"
        text_surf = self.font.render(hp_text, True, WHITE)
        surf.blit(text_surf, (text_x, text_y))

        # HP bar (right side of text) - scaled to max_hp (max 100 units)
        bar_x = text_x + 70
        bar_y = text_y + 2
        max_bar_w = 100  # Maximum bar width in pixels (for 100 HP)
        # Scale bar width based on max_hp, capped at 100 pixels
        bar_w = min(max_bar_w, su.max_hp)
        bar_h = 14

        hp_ratio = max(0, su.hp) / max(1, su.max_hp)
        pygame.draw.rect(surf, BLACK, (bar_x, bar_y, bar_w, bar_h))
        pygame.draw.rect(surf, GREEN, (bar_x, bar_y, int(bar_w * hp_ratio), bar_h))
        pygame.draw.rect(surf, border, (bar_x, bar_y, bar_w, bar_h), 1)

        # Row 3: MP Bar + Text
        text_y += line_h
        mp = getattr(su, 'mp', 0)
        max_mp = getattr(su, 'max_mp', 0)
        mp_text = f"MP {mp}/{max_mp}"
        text_surf = self.font.render(mp_text, True, WHITE)
        surf.blit(text_surf, (text_x, text_y))

        # MP bar (right side of text) - scaled to max_mp (max 100 units)
        bar_y = text_y + 2

        if max_mp > 0:
            # Scale bar width based on max_mp, capped at 100 pixels
            bar_w = min(max_bar_w, max_mp)
            mp_ratio = max(0, mp) / max_mp
            pygame.draw.rect(surf, BLACK, (bar_x, bar_y, bar_w, bar_h))
            pygame.draw.rect(surf, BLUE, (bar_x, bar_y, int(bar_w * mp_ratio), bar_h))
            pygame.draw.rect(surf, border, (bar_x, bar_y, bar_w, bar_h), 1)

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
        anchor_px = (cx - fw // 2 - int(self.cam_x), cy - fh // 2 - int(self.cam_y))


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
            sx = x * TILE_SIZE - int(self.cam_x)
            sy = y * TILE_SIZE - int(self.cam_y)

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

        # Show AoE pattern during spell targeting
        if self.gs.phase == "spell_target_select" and self.gs.target_positions:
            from ..engine.actions import get_aoe_pattern
            from ..engine.magic import get_spell_level_profile

            # Get current target position
            target_idx = self.gs.target_index % len(self.gs.target_positions)
            target_pos = self.gs.target_positions[target_idx]

            # Get spell info to determine AoE pattern
            spell_family = self.gs.spell_family
            spell_level = self.gs.spell_level or 1

            if spell_family:
                prof = get_spell_level_profile(spell_family, spell_level)
                effect = prof.get("effect", {})
                aoe_pattern = effect.get("aoe_pattern", "single")

                # Highlight AoE pattern tiles
                aoe_tiles = get_aoe_pattern(aoe_pattern, target_pos)
                for pos in aoe_tiles:
                    # Use yellow/orange tint for AoE preview
                    blit_tile_overlay(pos, (255, 200, 0, 120))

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
        sx = x * TILE_SIZE - int(self.cam_x)
        sy = y * TILE_SIZE - int(self.cam_y)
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
        # Use animated cursor position if animating, otherwise use actual cursor
        if self.cursor_animating:
            x, y = self.cursor_anim_x, self.cursor_anim_y
        else:
            x, y = self.gs.cursor

        sx = int(x * TILE_SIZE) - int(self.cam_x)
        sy = int(y * TILE_SIZE) - int(self.cam_y)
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
        if self.gs.phase not in ("item_select", "item_select_give", "item_select_drop"):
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

        # Determine action from phase
        if self.gs.phase == "item_select_give":
            action = "Give"
        elif self.gs.phase == "item_select_drop":
            action = "Drop"
        else:
            action = "Use"

        header = f"{action} which item?"
        if u:
            header = f"{u.name}: {action} which item?"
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

    def draw_item_action_menu(self, surf):
        """Draw Use/Equip/Give/Drop action menu"""
        if self.gs.phase != "item_action_select":
            return

        panel_w = 200
        panel_h = 4 * 30 + 40
        panel_x = (self.BASE_W - panel_w) // 2
        panel_y = (self.BASE_H - panel_h) // 2

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))
        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))

        header = "Item Action"
        surf.blit(self.font_big.render(header, True, WHITE), (panel_x + 10, panel_y + 4))

        actions = ["Use", "Equip", "Give", "Drop"]
        start_y = panel_y + 34
        for i, action in enumerate(actions):
            y = start_y + i * 30
            selected = (i == self.gs.item_action_index)

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, 26)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)

            color = MENU_HILITE if selected else WHITE
            text = self.font_big.render(action, True, color)
            surf.blit(text, (panel_x + 20, y))

    def draw_equip_weapon_menu(self, surf):
        """Draw weapon selection menu with stat preview"""
        if self.gs.phase != "equip_weapon_select":
            return

        u = self.gs.current_unit()
        if not u or not hasattr(self.gs, 'equip_weapon_options'):
            return

        from ..engine.equipment import get_stat_delta

        panel_w = 450
        options = self.gs.equip_weapon_options
        visible = min(len(options), 6)
        panel_h = 34 + UI_PADDING + visible * 35 + UI_PADDING

        panel_x, panel_y = 10, self.ui_y + 10

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))
        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))

        header = f"{u.name}: Equip which weapon?"
        surf.blit(self.font_big.render(header, True, WHITE), (panel_x + 10, panel_y + 4))

        idx = self.gs.item_index % len(options)
        start_y = panel_y + 34 + UI_PADDING

        for i, weapon_key in enumerate(options[:visible]):
            y = start_y + i * 35
            selected = (i == idx)
            is_equipped = (weapon_key == getattr(u, "equipped_weapon", None))

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, 32)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12
                py = y + 16
                pygame.draw.polygon(surf, WHITE, [(px, py), (px + 10, py - 6), (px + 10, py + 6)])

            # Display name
            if weapon_key == "None":
                display_name = "None (Unequip)"
            else:
                prof = get_item_profile(weapon_key)
                display_name = prof.get("name", weapon_key)
                if is_equipped:
                    display_name = f"[E] {display_name}"

            color = MENU_HILITE if selected else WHITE
            text = self.font_big.render(display_name, True, color)
            surf.blit(text, (panel_x + 28, y))

            # Show stat delta for selected weapon
            if selected:
                delta = get_stat_delta(u, weapon_key if weapon_key != "None" else None)
                delta_x = panel_x + 250
                for stat in ["attack", "defense"]:
                    change = delta.get(stat, 0)
                    if change != 0:
                        if change > 0:
                            delta_text = f"{stat.capitalize()}: +{change}"
                            delta_color = (100, 255, 100)
                        else:
                            delta_text = f"{stat.capitalize()}: {change}"
                            delta_color = (255, 100, 100)

                        text = self.font.render(delta_text, True, delta_color)
                        surf.blit(text, (delta_x, y + 2))
                        delta_x += 100

    def draw_spell_menu(self, surf):
        """Draw spell family selection menu."""
        if self.gs.phase != "spell_select":
            return

        panel_w = 280
        panel_x, panel_y = 10, self.ui_y + 10

        u = self.gs.current_unit()
        if not u:
            return

        # Get available spell families
        from ..engine.magic import get_available_families, get_family_display_name
        families = get_available_families(u)

        visible = max(1, min(len(families), 6))
        panel_h = 34 + UI_PADDING + visible * ITEM_H + UI_PADDING

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))
        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))

        header = f"{u.name}: Cast which spell?"
        surf.blit(self.font_big.render(header, True, WHITE), (panel_x + 10, panel_y + 4))

        if not families:
            surf.blit(self.font_big.render("(No spells)", True, WHITE), (panel_x + 10, panel_y + 40))
            return

        idx = self.gs.spell_index % len(families)

        start_y = panel_y + 34 + UI_PADDING
        for i, family_key in enumerate(families[:visible]):
            y = start_y + i * ITEM_H
            selected = (i == idx)

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, ITEM_H)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12
                py = y + ITEM_H // 2
                pygame.draw.polygon(surf, WHITE, [(px, py), (px + 10, py - 6), (px + 10, py + 6)])

            display_name = get_family_display_name(family_key)
            color = MENU_HILITE if selected else WHITE
            surf.blit(self.font_big.render(display_name, True, color), (panel_x + 28, y))

    def draw_spell_level_menu(self, surf):
        """Draw spell level selection submenu."""
        if self.gs.phase != "spell_level_select":
            return

        panel_w = 280
        panel_x, panel_y = 10, self.ui_y + 10

        u = self.gs.current_unit()
        if not u or not self.gs.spell_family:
            return

        # Get unlocked levels for this family
        from ..engine.magic import get_unlocked_levels, get_spell_level_profile, get_family_display_name
        levels = get_unlocked_levels(u, self.gs.spell_family)

        if not levels:
            return

        visible = max(1, min(len(levels), 6))
        panel_h = 34 + UI_PADDING + visible * ITEM_H + UI_PADDING

        pygame.draw.rect(surf, MENU_BG, (panel_x, panel_y, panel_w, panel_h))
        pygame.draw.rect(surf, (55, 55, 65), (panel_x, panel_y, panel_w, 28))

        family_name = get_family_display_name(self.gs.spell_family)
        header = f"{family_name}: Choose level"
        surf.blit(self.font_big.render(header, True, WHITE), (panel_x + 10, panel_y + 4))

        idx = self.gs.spell_level_index % len(levels)

        start_y = panel_y + 34 + UI_PADDING
        for i, level in enumerate(levels[:visible]):
            y = start_y + i * ITEM_H
            selected = (i == idx)

            if selected:
                sel_rect = pygame.Rect(panel_x + 6, y - 2, panel_w - 12, ITEM_H)
                pygame.draw.rect(surf, MENU_SEL_BG, sel_rect)
                px = panel_x + 12
                py = y + ITEM_H // 2
                pygame.draw.polygon(surf, WHITE, [(px, py), (px + 10, py - 6), (px + 10, py + 6)])

            # Get spell profile for this level
            prof = get_spell_level_profile(self.gs.spell_family, level)
            mp_cost = int(prof.get("mp_cost", 0) or 0)

            label = f"Level {level}  ({mp_cost} MP)"
            color = MENU_HILITE if selected else WHITE
            surf.blit(self.font_big.render(label, True, color), (panel_x + 28, y))

    def draw_inspect_panel(self, surf):
        """Draw full-screen inspect panel with character portrait and stats."""
        if self.gs.phase != "inspect" or not self.gs.inspected_unit_id:
            return
        u = self.gs.unit_by_id(self.gs.inspected_unit_id)
        if not u:
            return

        # Full-screen centered panel
        panel_w = 700
        panel_h = 600
        panel_x = (self.BASE_W - panel_w) // 2
        panel_y = (self.BASE_H - panel_h) // 2

        # Deep blue background (like message boxes)
        bg = (28, 48, 96)
        border = (200, 220, 255)
        shadow = (0, 0, 0)

        # Draw shadow, then panel with border
        pygame.draw.rect(surf, shadow, (panel_x + 4, panel_y + 4, panel_w, panel_h), border_radius=10)
        pygame.draw.rect(surf, bg, (panel_x, panel_y, panel_w, panel_h), border_radius=10)
        pygame.draw.rect(surf, border, (panel_x, panel_y, panel_w, panel_h), 3, border_radius=10)

        # Layout: Portrait on left (200px), info on right
        portrait_w = 200
        portrait_h = 200
        portrait_x = panel_x + 20
        portrait_y = panel_y + 20

        # Draw portrait (unit sprite scaled up)
        sprite_key = getattr(u, 'sprite', u.name.lower())
        pair = self.char_images.get_pair(sprite_key)
        map_sprite = pair.get("map") if pair else None
        if map_sprite:
            scaled_sprite = pygame.transform.scale(map_sprite, (portrait_w, portrait_h))
            surf.blit(scaled_sprite, (portrait_x, portrait_y))
        else:
            # Fallback: draw colored circle
            color = BLUE if u.team == "blue" else RED
            center = (portrait_x + portrait_w // 2, portrait_y + portrait_h // 2)
            pygame.draw.circle(surf, color, center, portrait_w // 2)

        # Info column (right side)
        info_x = portrait_x + portrait_w + 30
        info_y = portrait_y
        line_h = 24

        # Status/buff indicators at the very top
        status_indicators = []

        # Check for status effects
        for effect in getattr(u, 'status_effects', []):
            effect_type = effect.get('type', '')
            turns = effect.get('turns_left', 0)
            if effect_type == 'poison':
                status_indicators.append(f"POISONED ({turns})")
            elif effect_type == 'sleep':
                status_indicators.append(f"ASLEEP ({turns})")
            elif effect_type == 'stun':
                status_indicators.append(f"STUNNED ({turns})")
            elif effect_type == 'dispel':
                status_indicators.append(f"DISPELLED ({turns})")

        # Check for stat modifiers (buffs/debuffs)
        stat_mods = getattr(u, 'stat_modifiers', {})
        for stat, mods in stat_mods.items():
            total_mod = sum(m.get('amount', 0) for m in mods)
            max_turns = max(m.get('turns_left', 0) for m in mods) if mods else 0
            if total_mod > 0:
                status_indicators.append(f"BOOSTED {stat.upper()} +{total_mod} ({max_turns})")
            elif total_mod < 0:
                status_indicators.append(f"REDUCED {stat.upper()} {total_mod} ({max_turns})")

        # Display indicators
        if status_indicators:
            indicator_y = info_y
            for indicator in status_indicators:
                # Use a warning yellow/red color for negative effects, green for positive
                if any(word in indicator for word in ['POISONED', 'ASLEEP', 'STUNNED', 'DISPELLED', 'REDUCED']):
                    color = (255, 100, 100)  # Light red for negative effects
                else:
                    color = (100, 255, 100)  # Light green for buffs

                indicator_surf = self.font.render(indicator, True, color)
                surf.blit(indicator_surf, (info_x, indicator_y))
                indicator_y += line_h

            info_y = indicator_y + 10  # Add spacing after indicators

        # Header: Name (and Class for allies only)
        name_surf = self.font_big.render(u.name, True, HIGHLIGHT)
        surf.blit(name_surf, (info_x, info_y))
        info_y += 30

        # Only show class for allies
        if u.team == "blue":
            class_surf = self.font.render(u.class_name, True, TEXT_COLOR)
            surf.blit(class_surf, (info_x, info_y))
            info_y += line_h

        # Stats - build list based on team
        stats = []

        # Level and EXP only for allies
        if u.team == "blue":
            stats.append(f"Level: {getattr(u, 'level', 1)}")
            stats.append(f"EXP: {getattr(u, 'exp', 0)}")

        # HP/MP for everyone
        stats.append(f"HP: {u.hp}/{u.max_hp}")
        stats.append(f"MP: {getattr(u, 'mp', 0)}/{getattr(u, 'max_mp', 0)}")
        stats.append("")

        # Combat stats for everyone
        stats.append(f"Attack: {u.attack}")
        stats.append(f"Defense: {u.defense}")
        stats.append(f"Agility: {u.agility}")
        stats.append(f"Move: {u.move}")
        stats.append("")

        # Weapon for everyone (now using equipped_weapon)
        stats.append(f"Weapon: {get_item_name(u.equipped_weapon) if u.equipped_weapon else 'None'}")

        for stat in stats:
            if stat:
                stat_surf = self.font.render(stat, True, TEXT_COLOR)
                surf.blit(stat_surf, (info_x, info_y))
            info_y += line_h

        # Items section
        info_y += 10
        items_title = self.font.render("Items:", True, HIGHLIGHT)
        surf.blit(items_title, (info_x, info_y))
        info_y += line_h

        inv = getattr(u, 'inventory', [])
        if inv:
            from collections import Counter
            counts = Counter(inv)
            for item_key, count in counts.items():
                item_name = get_item_name(item_key)
                item_text = f"{item_name} x{count}" if count > 1 else item_name
                item_surf = self.font.render(item_text, True, TEXT_COLOR)
                surf.blit(item_surf, (info_x + 10, info_y))
                info_y += line_h
        else:
            none_surf = self.font.render("None", True, TEXT_COLOR)
            surf.blit(none_surf, (info_x + 10, info_y))
            info_y += line_h

        # Spells section
        info_y += 10
        spells_title = self.font.render("Spells:", True, HIGHLIGHT)
        surf.blit(spells_title, (info_x, info_y))
        info_y += line_h

        # Use hierarchical spell system
        from ..engine.magic import get_available_families, get_unlocked_levels, get_family_display_name
        families = get_available_families(u)
        if families:
            for family_key in families:
                levels = get_unlocked_levels(u, family_key)
                if levels:
                    max_level = max(levels)
                    family_name = get_family_display_name(family_key)
                    spell_text = f"{family_name} L{max_level}"
                    spell_surf = self.font.render(spell_text, True, TEXT_COLOR)
                    surf.blit(spell_surf, (info_x + 10, info_y))
                    info_y += line_h
        else:
            none_surf = self.font.render("None", True, TEXT_COLOR)
            surf.blit(none_surf, (info_x + 10, info_y))

        # Footer: Instructions
        footer_y = panel_y + panel_h - 30
        footer_text = "ESC or Space: Close"
        footer_surf = self.font.render(footer_text, True, TEXT_COLOR)
        footer_x = panel_x + (panel_w - footer_surf.get_width()) // 2
        surf.blit(footer_surf, (footer_x, footer_y))


    
    def draw_target_select(self, surf):
        if self.gs.phase not in ("target_select", "item_target_select", "spell_target_select"):
            return
        if not self.gs.target_positions:
            return

        tx, ty = self.gs.target_positions[self.gs.target_index]
        sx = tx * TILE_SIZE - int(self.cam_x)
        sy = ty * TILE_SIZE - int(self.cam_y)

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
        elif self.gs.phase == "item_action_select":
            item_action_confirm(self.gs)
        elif self.gs.phase == "equip_weapon_select":
            equip_weapon_confirm(self.gs)
        elif self.gs.phase == "item_select_give":
            item_select_give_confirm(self.gs)
        elif self.gs.phase == "give_target_select":
            give_item_confirm(self.gs)
        elif self.gs.phase == "item_select_drop":
            item_select_drop_confirm(self.gs)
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
            # Select spell family → go to level selection
            from ..engine.magic import get_available_families
            u = self.gs.current_unit()
            if not u:
                return

            families = get_available_families(u)
            if not families:
                self.gs.message = "No spells."
                self.gs.phase = "menu"
                return

            idx = self.gs.spell_index % len(families)
            self.gs.spell_family = families[idx]
            self.gs.spell_level_index = 0
            self.gs.phase = "spell_level_select"
            self.gs.message = "Select spell level (↑/↓), Enter to cast, ESC to go back."

        elif self.gs.phase == "spell_level_select":
            # Select level → proceed to targeting
            from ..engine.magic import get_unlocked_levels, get_spell_level_profile
            from ..engine.actions import compute_spell_targets, compute_spell_area

            u = self.gs.current_unit()
            if not u or not self.gs.spell_family:
                return

            levels = get_unlocked_levels(u, self.gs.spell_family)
            if not levels:
                return

            idx = self.gs.spell_level_index % len(levels)
            selected_level = levels[idx]

            # Get spell profile
            prof = get_spell_level_profile(self.gs.spell_family, selected_level)
            mp_cost = int(prof.get("mp_cost", 0) or 0)

            # Check MP
            if u.mp < mp_cost:
                self.gs.message = "Not enough MP."
                return

            # Store selected spell info
            self.gs.spell_key = self.gs.spell_family  # family key
            self.gs.spell_level = selected_level

            # Compute targets
            targets = compute_spell_targets(self.gs, self.gs.spell_family, selected_level)
            if not targets:
                self.gs.message = "No valid targets in range."
                return

            self.gs.target_positions = targets
            self.gs.target_index = 0

            # Compute spell area (for visualization)
            area = compute_spell_area(self.gs, self.gs.spell_family, selected_level)
            self.gs.attack_area = area

            # Move to targeting phase
            self.gs.phase = "spell_target_select"
            spell_name = prof.get("name", self.gs.spell_family)
            self.gs.message = f"{spell_name} Level {selected_level}: Enter to cast. ESC to cancel."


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
    def run(self) -> str:
        """
        Run the battle scene.

        Returns:
            "victory" if blue team wins
            "defeat" if red team wins
            "quit" if player quits
        """
        running = True
        while running:
            _dt = self.clock.tick(60)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "quit"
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
                    # Special handling for sleep_pause - any key skips the wait
                    if self.gs.phase == "sleep_pause":
                        from ..engine.actions import end_unit_action
                        end_unit_action(self.gs)
                        continue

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
                        # Try to load saved profile roster first
                        try:
                            from ..engine.saveio import load_profile
                            profile_units, campaign, _ = load_profile(self.profile)

                            if profile_units:
                                # Restart with saved roster (preserves progression)
                                self.gs = start_battle(self.map_name, blue_override_units=profile_units)
                            else:
                                # No saved roster, use fresh (new campaign)
                                self.gs = start_battle(self.map_name)
                        except:
                            # Save doesn't exist or error, use fresh roster
                            self.gs = start_battle(self.map_name)

                        # Clear defeat flag
                        if hasattr(self, '_defeat_handled'):
                            delattr(self, '_defeat_handled')
                        if hasattr(self, '_victory_handled'):
                            delattr(self, '_victory_handled')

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

                    # --- Inspect mode - close on any key ---
                    if self.gs.phase == "inspect":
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
                        # ESC from normal gameplay - check if in overworld mode (has accomplished)
                        # If so, return to overworld
                        if self.gs.phase == "move_select" and not self.gs.winner:
                            # Let menu ESC handle it; but if we're in top-level move select
                            # we could offer quit. For now, fall through to normal menu handling.
                            pass

                    # --- Target selection ---
                    if self.gs.phase in ("target_select", "item_target_select", "spell_target_select", "give_target_select"):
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
                            elif self.gs.phase == "give_target_select":
                                cancel_item_to_action(self.gs)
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
                        elif self.gs.phase == "item_action_select":
                            self.gs.item_action_index = (self.gs.item_action_index - 1) % 4  # Use/Equip/Give/Drop
                        elif self.gs.phase == "equip_weapon_select":
                            if hasattr(self.gs, 'equip_weapon_options') and self.gs.equip_weapon_options:
                                self.gs.item_index = (self.gs.item_index - 1) % len(self.gs.equip_weapon_options)
                        elif self.gs.phase in ("item_select", "item_select_give", "item_select_drop"):
                            su = self.gs.current_unit()
                            stacks = self._inventory_stacks(su)
                            if stacks:
                                self.gs.item_index = (self.gs.item_index - 1) % len(stacks)
                        elif self.gs.phase == "spell_select":
                            from ..engine.magic import get_available_families
                            su = self.gs.current_unit()
                            if su:
                                families = get_available_families(su)
                                if families:
                                    self.gs.spell_index = (self.gs.spell_index - 1) % len(families)
                        elif self.gs.phase == "spell_level_select":
                            from ..engine.magic import get_unlocked_levels
                            su = self.gs.current_unit()
                            if su and self.gs.spell_family:
                                levels = get_unlocked_levels(su, self.gs.spell_family)
                                if levels:
                                    self.gs.spell_level_index = (self.gs.spell_level_index - 1) % len(levels)
                        else:
                            self.move_cursor(0, -1)
                    elif event.key == pygame.K_DOWN:
                        if self.gs.phase == "menu":
                            self.gs.menu_index = (self.gs.menu_index + 1) % len(MENU_ITEMS)
                        elif self.gs.phase == "item_action_select":
                            self.gs.item_action_index = (self.gs.item_action_index + 1) % 4  # Use/Equip/Give/Drop
                        elif self.gs.phase == "equip_weapon_select":
                            if hasattr(self.gs, 'equip_weapon_options') and self.gs.equip_weapon_options:
                                self.gs.item_index = (self.gs.item_index + 1) % len(self.gs.equip_weapon_options)
                        elif self.gs.phase in ("item_select", "item_select_give", "item_select_drop"):
                            su = self.gs.current_unit()
                            stacks = self._inventory_stacks(su)
                            if stacks:
                                self.gs.item_index = (self.gs.item_index + 1) % len(stacks)
                        elif self.gs.phase == "spell_select":
                            from ..engine.magic import get_available_families
                            su = self.gs.current_unit()
                            if su:
                                families = get_available_families(su)
                                if families:
                                    self.gs.spell_index = (self.gs.spell_index + 1) % len(families)
                        elif self.gs.phase == "spell_level_select":
                            from ..engine.magic import get_unlocked_levels
                            su = self.gs.current_unit()
                            if su and self.gs.spell_family:
                                levels = get_unlocked_levels(su, self.gs.spell_family)
                                if levels:
                                    self.gs.spell_level_index = (self.gs.spell_level_index + 1) % len(levels)
                        else:
                            self.move_cursor(0, 1)

                    elif event.key == pygame.K_ESCAPE:
                        if self.gs.phase == "item_action_select":
                            cancel_item_action_to_menu(self.gs)
                        elif self.gs.phase == "equip_weapon_select":
                            cancel_item_to_action(self.gs)
                        elif self.gs.phase in ("item_select", "item_select_give", "item_select_drop"):
                            cancel_item_to_action(self.gs)
                        elif self.gs.phase == "spell_level_select":
                            # Go back to family selection
                            self.gs.phase = "spell_select"
                            self.gs.message = "Cast which spell? (↑/↓), Enter to select, ESC to go back."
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
                    # Check for turn change and tick AI status effects
                    if su.id != self.prev_unit_id:
                        from ..engine.actions import tick_unit_effects, end_unit_action

                        # Tick status effects and buffs at start of AI turn
                        tick_result = tick_unit_effects(su)
                        # (Poison damage now happens at END of turn)

                        # Check if AI unit is incapacitated (sleep/stun)
                        if su.is_incapacitated():
                            self.gs.message = f"{su.name} is asleep and cannot act!"
                            # Set timer for 1 second message display before ending turn
                            self.sleep_message_until_ms = pygame.time.get_ticks() + 1000
                            self.gs.phase = "sleep_pause"  # New phase to block input
                            self.prev_unit_id = None  # Reset so next unit gets checked
                            continue

                        # Track that we've processed this AI unit's turn start
                        self.prev_unit_id = su.id

                    # Start AI turn if not incapacitated
                    self.start_ai_turn()
                if self.gs.phase in ("ai_moving", "ai_pause"):
                    self.tick_ai()

            # --- attack sequencing ---
            if self.gs.phase == "attack_anim":
                self.tick_attack_sequence()

            # --- sleep pause handling ---
            if self.gs.phase == "sleep_pause":
                now = pygame.time.get_ticks()
                # Check if timer expired or any key pressed
                if now >= self.sleep_message_until_ms:
                    # Timer expired, end turn
                    from ..engine.actions import end_unit_action
                    end_unit_action(self.gs)

            # --- poison damage handling ---
            if self.gs.phase == "poison_damage":
                # Apply poison damage and show centered message
                if hasattr(self.gs, 'pending_poison') and self.gs.pending_poison:
                    poison_info = self.gs.pending_poison
                    unit = self.gs.unit_by_id(poison_info["unit_id"])

                    if unit and not hasattr(self, 'poison_message_until_ms'):
                        # First time entering this phase - apply damage
                        from ..engine.actions import apply_poison_damage
                        result = apply_poison_damage(unit)

                        # Set centered message
                        dmg = result["poison_damage"]
                        if result["died"]:
                            self.gs.message = f"{unit.name} was damaged {dmg} by the poison and died!"
                        else:
                            self.gs.message = f"{unit.name} was damaged {dmg} by the poison!"

                        # Set timer for 1 second
                        self.poison_message_until_ms = pygame.time.get_ticks() + 1000

                # Check if timer expired
                if hasattr(self, 'poison_message_until_ms'):
                    now = pygame.time.get_ticks()
                    if now >= self.poison_message_until_ms:
                        # Timer expired - finish ending turn
                        del self.poison_message_until_ms
                        self.gs.pending_poison = None

                        # Now actually end the turn
                        self.gs.move_targets = []
                        self.gs.attack_targets = []
                        self.gs.attack_area = []
                        self.gs.preview_pos = None
                        self.gs.phase = "move_select"
                        self.gs.check_win()
                        if not self.gs.winner:
                            self.gs.advance_turn()

            if self.gs.phase == "move_select":
                su = self.gs.current_unit()
                # Detect turn change and tick status effects
                if su.id != self.prev_unit_id:
                    from ..engine.actions import tick_unit_effects, end_unit_action

                    # Tick status effects and buffs at start of turn
                    tick_result = tick_unit_effects(su)
                    # (Poison damage now happens at END of turn)

                    # Check if unit is incapacitated (sleep/stun)
                    if su.is_incapacitated():
                        self.gs.message = f"{su.name} is asleep and cannot act!"
                        # Set timer for 1 second message display before ending turn
                        self.sleep_message_until_ms = pygame.time.get_ticks() + 1000
                        self.gs.phase = "sleep_pause"  # New phase to block input
                        self.prev_unit_id = None  # Reset so next unit gets checked
                        continue

                    # Turn changed - animate cursor from old position to new unit
                    old_cursor = (self.cursor_anim_x, self.cursor_anim_y) if not self.cursor_animating else self.gs.cursor
                    self.start_cursor_animation(old_cursor, (su.x, su.y))
                    self.prev_unit_id = su.id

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

            # Handle defeat/victory detection
            if self.gs.winner == "red" and not hasattr(self, '_defeat_handled'):
                self._handle_defeat()
                self._defeat_handled = True
                # Return defeat after showing message for a moment
                return "defeat"
            elif self.gs.winner == "blue" and not hasattr(self, '_victory_handled'):
                self.gs.message = "PyNing Force wins! Returning to overworld..."
                self._victory_handled = True
                # Return victory after showing message for a moment
                return "victory"

            # Tick smooth animations
            self.tick_camera_scroll()
            self.tick_cursor_animation()

            # Update camera to follow cursor (centered on active unit during their turn)
            su = self.gs.current_unit()
            center_camera = (su and self.gs.phase == "move_select")
            self.update_camera_to_cursor(center=center_camera)

            # draw on canvas
            self.canvas.fill((25,25,25))
            self.draw_grid(self.canvas)
            self.draw_ranges(self.canvas)
            self.draw_units(self.canvas)
            self.draw_effects(self.canvas)
            self.draw_cursor(self.canvas)
            self.draw_target_select(self.canvas)
            self.draw_current_turn_indicator(self.canvas)
            self.draw_ui_bar(self.canvas)
            self.draw_inspect_panel(self.canvas)
            self.draw_menu(self.canvas)
            self.draw_item_action_menu(self.canvas)
            self.draw_item_menu(self.canvas)
            self.draw_equip_weapon_menu(self.canvas)
            self.draw_spell_menu(self.canvas)
            self.draw_spell_level_menu(self.canvas)
            self.draw_message_box(self.canvas)


            # scale to window
            win_w, win_h = self.window.get_size()
            scaled = pygame.transform.smoothscale(self.canvas, (win_w, win_h))
            self.window.blit(scaled, (0, 0))
            pygame.display.flip()
