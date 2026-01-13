# pyningforce/scenes/overworld.py
import pygame
import json
import os
from importlib.resources import files
from typing import Optional, Tuple, List, Dict, Set

from ..engine.grid import Grid, TERRAIN
from ..engine.models import Unit
from ..engine.saveio import save_profile, load_profile
from ..render.assets import load_tile_images, load_character_images
from .battle import BattleScene
from ..engine.state import start_battle

TILE_SIZE = 96

# Colors
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
DARK = (30, 30, 30)
CURSOR = (255, 230, 120)
UI_BG = (35, 35, 40)
TEXT_COLOR = (220, 220, 220)
HIGHLIGHT = (255, 200, 100)


def in_bounds(cols: int, rows: int, x: int, y: int) -> bool:
    return 0 <= x < cols and 0 <= y < rows


class OverworldScene:
    def __init__(self, profile: str):
        """
        Initialize the overworld scene.

        Args:
            profile: The player's profile name
        """
        self.profile = profile

        # Load profile data first to determine starting area
        new_profile = False
        try:
            self.profile_units, campaign, _ = load_profile(self.profile)
        except FileNotFoundError:
            # New profile - initialize starting roster from template
            new_profile = True
            from ..engine.state import load_roster, _unit_from_roster

            roster = load_roster()
            # Starting team: Will, Jeremy, Steven, Ana, Jake (first 5 blue units in roster)
            blue_roster = [entry for entry in roster if entry.get("team") == "blue"][:5]

            self.profile_units = []
            for i, entry in enumerate(blue_roster):
                unit = _unit_from_roster(
                    uid=f"unit_{i}",
                    team="blue",
                    spawn_xy={"x": 0, "y": 0},
                    entry=entry
                )
                self.profile_units.append(unit)

            campaign = {}

        # Extract campaign data
        self.accomplished: Dict[str, bool] = campaign.get("accomplished", {})
        self.recruited: List[str] = campaign.get("recruited", [])
        self.gold: int = campaign.get("gold", 100)  # Start with 100 gold
        ow_pos = campaign.get("overworld_position")
        self.campaign = campaign  # Store full campaign for later updates

        # Determine current area (default to village for new games)
        self.current_area = campaign.get("current_area", "village")

        # Load map data based on current area
        area_to_map = {
            "village": "village.json",
            "field": "overworld_ch0.json",
            "test_village": "ch0-village.tmx"  # TMX test map
        }
        self.map_name = area_to_map.get(self.current_area, "village.json")
        self.map_data = self._load_map_json(self.map_name)

        # Create grid from map data
        tiles = self.map_data["tiles"]
        self.grid = Grid(w=self.map_data["w"], h=self.map_data["h"], tiles=tiles)
        self.cols, self.rows = self.grid.w, self.grid.h

        # Player position
        if ow_pos and isinstance(ow_pos, list) and len(ow_pos) == 2:
            self.player_pos = (int(ow_pos[0]), int(ow_pos[1]))
        else:
            # Use spawn from map
            spawn = self.map_data.get("player_spawn", {"x": 5, "y": 6})
            self.player_pos = (spawn["x"], spawn["y"])

        # Battle triggers and transitions
        self.battle_triggers = self.map_data.get("battle_triggers", [])
        self.transitions = self.map_data.get("transitions", [])

        # Pygame setup - reuse existing window instead of creating new one
        self.window = pygame.display.get_surface()
        if not self.window:
            # Fallback if no window exists
            WIN_W, WIN_H = 1024, 768
            self.window = pygame.display.set_mode((WIN_W, WIN_H), pygame.RESIZABLE)
        pygame.display.set_caption("PyningForce - Overworld")
        self.clock = pygame.time.Clock()

        WIN_W, WIN_H = self.window.get_size()
        self.BASE_W = WIN_W
        self.BASE_H = WIN_H

        # UI height
        self.UI_H = 120
        self.view_w = self.BASE_W
        self.view_h = self.BASE_H - self.UI_H
        self.ui_y = self.view_h

        # Camera in pixels
        self.cam_x = 0
        self.cam_y = 0

        self.canvas = pygame.Surface((self.BASE_W, self.BASE_H))

        # Fonts
        self.font = pygame.font.SysFont(None, 20)
        self.font_big = pygame.font.SysFont(None, 28)

        # Load images
        self.tile_images = load_tile_images(TILE_SIZE)
        self.char_images = load_character_images(map_size=TILE_SIZE, battle_size=256)

        # Get Will's sprite (main character)
        self.player_sprite = self._get_player_sprite()

        # Facing direction (for Talk/Search)
        self.facing = (0, 1)  # Default facing down (0, 1)

        # Menu system
        self.phase = "explore"  # explore, menu, char_select, item_menu, magic_menu, status, showing_message, etc.
        self.menu_index = 0
        self.char_index = 0
        self.item_index = 0
        self.selected_char = None  # Unit selected in character list
        self.selected_item = None  # Item key selected
        self.selected_item_action = None  # Action selected (Use/Equip/Give/Drop)
        self.equip_weapon_options = []  # List of weapon keys + "None" for equip menu

        # Menu items
        self.MAIN_MENU_ITEMS = ["Item", "Magic", "Status", "Search"]  # Search becomes Talk when facing NPC

        # NPCs from map (filter by prerequisites and recruited status)
        self.npcs = self._load_npcs_with_prerequisites()

        # Decor system
        self.decor = self.map_data.get("decor", [])
        self.decor_base = self._build_placeholder_decor_base()
        self._decor_scaled_cache: dict[tuple[str, int, int], pygame.Surface] = {}

        # Message system
        self.message = ""
        self.previous_phase = "explore"  # Store phase before showing message
        self.speaker_npc = None  # NPC data for dialogue portraits
        self.text_reveal_progress = 0  # Typewriter animation progress
        self.text_reveal_speed = 2  # Characters revealed per frame

        # Movement state for continuous walking
        self.move_delay_ms = 150  # Milliseconds between steps
        self.last_move_time = 0   # Track last movement time

        # Save immediately if this is a new profile
        if new_profile:
            self._save_state()

    def _load_npcs_with_prerequisites(self) -> List[dict]:
        """Filter NPCs based on prerequisites and recruited status."""
        all_npcs = self.map_data.get("npcs", [])
        filtered_npcs = []

        for npc in all_npcs:
            prereq = npc.get("prerequisite")

            # Skip if prerequisite not met
            if prereq and not self.accomplished.get(prereq, False):
                continue

            # Skip if already recruited
            if npc.get("recruitable"):
                npc_id = npc.get("id")
                if npc_id in self.recruited:
                    continue

            filtered_npcs.append(npc)

        return filtered_npcs

    def _build_placeholder_decor_base(self) -> dict[str, pygame.Surface]:
        """
        Load or create decor base images.
        Uses the building asset as placeholder, or creates procedural graphics if not found.
        """
        out: dict[str, pygame.Surface] = {}

        # Try to load the building asset
        try:
            from importlib.resources import files
            asset_path = files("pyningforce.assets.tiles").joinpath("long_building_interior.png")
            building_img = pygame.image.load(str(asset_path)).convert_alpha()
            out["building"] = building_img
        except Exception as e:
            print(f"Could not load building asset, using placeholder: {e}")
            # Fallback to procedural building
            s = pygame.Surface((TILE_SIZE * 2, TILE_SIZE * 2), pygame.SRCALPHA)
            s.fill((120, 80, 60))  # Brown building color
            pygame.draw.rect(s, (90, 60, 40), pygame.Rect(4, 4, TILE_SIZE * 2 - 8, TILE_SIZE * 2 - 8), 4)
            out["building"] = s

        return out

    def _get_decor_image(self, key: str, w_tiles: int, h_tiles: int) -> pygame.Surface | None:
        """Get or create a scaled decor image with caching."""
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

    def _load_map_json(self, map_name: str) -> dict:
        """Load map from JSON or TMX file"""
        try:
            path = files("pyningforce.content.maps").joinpath(map_name)

            # Detect file type
            if map_name.endswith(".tmx"):
                # Load TMX map
                from ..loaders.tmx_loader import load_tmx_map
                mapping_path = files("pyningforce.content.tilesets").joinpath("tileset_mapping.json")
                return load_tmx_map(str(path), str(mapping_path))
            else:
                # Load JSON map (existing behavior)
                with path.open("r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            print(f"Error loading {map_name}: {e}")
            import traceback
            traceback.print_exc()
            # Return minimal fallback
            return {
                "w": 12,
                "h": 8,
                "tiles": [["P"] * 12 for _ in range(8)],
                "player_spawn": {"x": 6, "y": 7},
                "battle_triggers": []
            }

    def _load_unit_from_roster(self, roster_name: str, roster_file: str = "roster.json") -> Optional[Unit]:
        """Load a unit template from roster file by name."""
        try:
            # Try loading from specified roster file
            path = files("pyningforce.content").joinpath(roster_file)
            with path.open("r", encoding="utf-8") as f:
                roster = json.load(f)

            # Find matching unit by name (case-insensitive)
            target = roster_name.strip().lower()
            for entry in roster:
                name = str(entry.get("name", "")).strip().lower()
                if name == target:
                    # Use the _unit_from_roster function from state.py
                    from ..engine.state import _unit_from_roster

                    # Create unit at position (0, 0) - position will be set by caller
                    unit = _unit_from_roster(
                        uid="temp",  # Will be reassigned
                        team="blue",
                        spawn_xy={"x": 0, "y": 0},
                        entry=entry
                    )
                    return unit

            return None

        except Exception as e:
            print(f"Error loading unit {roster_name} from {roster_file}: {e}")
            return None

    def _get_player_sprite(self) -> Optional[pygame.Surface]:
        """Get Will's sprite to represent the player on the overworld"""
        # Will is the main character
        pair = self.char_images.get_pair("Will")
        return pair.get("map") if pair else None

    def _is_trigger_available(self, trigger: dict) -> bool:
        """Check if a battle trigger can be activated"""
        # Already completed
        if self.accomplished.get(trigger["id"], False):
            return False

        # Check prerequisite
        prereq = trigger.get("prerequisite")
        if prereq is None:
            return True  # No prerequisite, always available

        # Prerequisite must be accomplished
        return self.accomplished.get(prereq, False)

    def _is_trigger_completed(self, trigger: dict) -> bool:
        """Check if a battle trigger is completed"""
        return self.accomplished.get(trigger["id"], False)

    def _get_trigger_at_pos(self, x: int, y: int) -> Optional[dict]:
        """Get battle trigger at position, if any"""
        for trigger in self.battle_triggers:
            if trigger["x"] == x and trigger["y"] == y:
                return trigger
        return None

    def _get_transition_at_pos(self, x: int, y: int) -> Optional[dict]:
        """Get area transition at position, if any"""
        for transition in self.transitions:
            if transition["x"] == x and transition["y"] == y:
                return transition
        return None

    def _transition_to_area(self, area_name: str, spawn_pos: Tuple[int, int]):
        """Transition to a different area"""
        # Update current area
        self.current_area = area_name

        # Map area names to map files
        area_to_map = {
            "village": "village.json",
            "field": "overworld_ch0.json",
            "test_village": "ch0-village.tmx"  # TMX test map
        }
        self.map_name = area_to_map.get(area_name, "village.json")

        # Load new map data
        self.map_data = self._load_map_json(self.map_name)

        # Update grid
        tiles = self.map_data["tiles"]
        self.grid = Grid(w=self.map_data["w"], h=self.map_data["h"], tiles=tiles)
        self.cols, self.rows = self.grid.w, self.grid.h

        # Update player position to spawn point
        self.player_pos = spawn_pos

        # Reload area-specific data
        self.battle_triggers = self.map_data.get("battle_triggers", [])
        self.transitions = self.map_data.get("transitions", [])
        self.npcs = self._load_npcs_with_prerequisites()

        # Reload decor for new area
        self.decor = self.map_data.get("decor", [])

        # Reset camera to follow player
        self.update_camera()

        # Save the transition
        self._save_state()

    def _save_state(self):
        """Save current overworld state"""
        # Build minimal GameState for roster save
        from ..engine.state import GameState

        # Update campaign data
        campaign = {
            "chapter0_index": 0,  # Keep for backward compatibility
            "accomplished": self.accomplished,
            "overworld_position": [self.player_pos[0], self.player_pos[1]],
            "current_area": self.current_area,
            "recruited": self.recruited,
            "gold": self.gold
        }

        # Create minimal GameState for roster
        temp_gs = GameState(
            grid=self.grid,
            units=self.profile_units,
            turn_queue=[],
            phase="deploy",
            winner=None
        )

        # Save roster WITHOUT battle snapshot
        save_profile(self.profile, temp_gs, self.map_name, campaign=campaign, save_snapshot=False)

    def update_camera(self):
        """Update camera to follow player with margin"""
        px, py = self.player_pos
        margin_tiles = 2
        margin = margin_tiles * TILE_SIZE

        # Player center in pixels
        cur_px_x = px * TILE_SIZE + TILE_SIZE // 2
        cur_px_y = py * TILE_SIZE + TILE_SIZE // 2

        # Desired bounds inside viewport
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
        """Draw the terrain tiles"""
        x0 = max(0, self.cam_x // TILE_SIZE)
        y0 = max(0, self.cam_y // TILE_SIZE)
        x1 = min(self.cols, x0 + self.view_w // TILE_SIZE + 2)
        y1 = min(self.rows, y0 + self.view_h // TILE_SIZE + 2)

        for x in range(x0, x1):
            for y in range(y0, y1):
                sx = x * TILE_SIZE - self.cam_x
                sy = y * TILE_SIZE - self.cam_y
                rect = pygame.Rect(sx, sy, TILE_SIZE, TILE_SIZE)

                tile_key = self.grid.tiles[y][x]
                img = self.tile_images.get(tile_key)
                if img:
                    surf.blit(img, rect)
                else:
                    # Fallback
                    pygame.draw.rect(surf, (100, 150, 100), rect)

    def draw_decor(self, surf):
        """
        Draw visual decor overlays that do NOT affect gameplay.
        Renders after tiles but before triggers/NPCs/player.
        """
        if not self.decor:
            return

        # Calculate visible tile bounds
        x0 = max(0, self.cam_x // TILE_SIZE)
        y0 = max(0, self.cam_y // TILE_SIZE)
        x1 = min(self.cols, x0 + self.view_w // TILE_SIZE + 2)
        y1 = min(self.rows, y0 + self.view_h // TILE_SIZE + 2)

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

            # Quick reject if fully off the visible tile window
            if (x + w) < x0 or x >= x1 or (y + h) < y0 or y >= y1:
                continue

            img = self._get_decor_image(key, w, h)
            if not img:
                continue

            sx = x * TILE_SIZE - self.cam_x
            sy = y * TILE_SIZE - self.cam_y
            surf.blit(img, (sx, sy))

    def draw_triggers(self, surf):
        """Draw battle trigger markers"""
        for trigger in self.battle_triggers:
            x, y = trigger["x"], trigger["y"]
            sx = x * TILE_SIZE - self.cam_x
            sy = y * TILE_SIZE - self.cam_y

            # Determine state
            completed = self._is_trigger_completed(trigger)
            available = self._is_trigger_available(trigger)

            # Choose color and alpha based on state
            if completed:
                # Completed: gray with checkmark
                color = [100, 100, 100]
                alpha = 150
            elif available:
                # Available: bright colored marker
                color = trigger["marker_color"]
                alpha = 180
            else:
                # Locked: dark gray
                color = [60, 60, 60]
                alpha = 150

            # Draw colored overlay
            overlay = pygame.Surface((TILE_SIZE, TILE_SIZE), pygame.SRCALPHA)
            overlay.fill((*color, alpha))
            surf.blit(overlay, (sx, sy))

            # Draw icon (simple text for now)
            if completed:
                # Checkmark
                icon_text = self.font_big.render("✓", True, WHITE)
            elif not available:
                # Lock
                icon_text = self.font_big.render("🔒", True, WHITE)
            else:
                # Exclamation for available
                icon_text = self.font_big.render("!", True, WHITE)

            icon_rect = icon_text.get_rect(center=(sx + TILE_SIZE // 2, sy + TILE_SIZE // 2))
            surf.blit(icon_text, icon_rect)

    def draw_npcs(self, surf):
        """Draw NPCs on the overworld"""
        for npc in self.npcs:
            x, y = npc.get("x", 0), npc.get("y", 0)
            sx = x * TILE_SIZE - self.cam_x
            sy = y * TILE_SIZE - self.cam_y

            # Get NPC sprite
            sprite_key = npc.get("sprite", "Priest")
            pair = self.char_images.get_pair(sprite_key)
            npc_sprite = pair.get("map") if pair else None

            if npc_sprite:
                surf.blit(npc_sprite, (sx, sy))
            else:
                # Fallback: draw a placeholder
                pygame.draw.circle(surf, (200, 200, 0), (sx + TILE_SIZE // 2, sy + TILE_SIZE // 2), TILE_SIZE // 3)

    def draw_player(self, surf):
        """Draw the player sprite (Will)"""
        px, py = self.player_pos
        sx = px * TILE_SIZE - self.cam_x
        sy = py * TILE_SIZE - self.cam_y

        if self.player_sprite:
            surf.blit(self.player_sprite, (sx, sy))
        else:
            # Fallback: draw a simple circle
            center = (sx + TILE_SIZE // 2, sy + TILE_SIZE // 2)
            pygame.draw.circle(surf, (100, 150, 255), center, TILE_SIZE // 3)

    def draw_ui(self, surf):
        """Draw the UI panel at the bottom"""
        ui_rect = pygame.Rect(0, self.ui_y, self.BASE_W, self.UI_H)
        pygame.draw.rect(surf, UI_BG, ui_rect)
        pygame.draw.line(surf, WHITE, (0, self.ui_y), (self.BASE_W, self.ui_y), 2)

        y_offset = self.ui_y + 10

        # Title
        title = self.font_big.render("Chapter 0 Overworld", True, HIGHLIGHT)
        surf.blit(title, (10, y_offset))
        y_offset += 30

        # Check if standing on trigger
        trigger = self._get_trigger_at_pos(*self.player_pos)
        if trigger:
            completed = self._is_trigger_completed(trigger)
            available = self._is_trigger_available(trigger)

            if completed:
                msg = f"✓ {trigger['name']} - Already completed"
                color = (150, 150, 150)
            elif available:
                msg = f"⭐ {trigger['name']} - Press Enter"
                color = HIGHLIGHT
            else:
                msg = f"🔒 {trigger['name']} - Complete previous battles first"
                color = (180, 180, 180)

            text = self.font.render(msg, True, color)
            surf.blit(text, (10, y_offset))
            y_offset += 25

        # Battle completion count
        completed_count = sum(1 for t in self.battle_triggers if self._is_trigger_completed(t))
        total_count = len(self.battle_triggers)
        progress = self.font.render(f"Battles: {completed_count}/{total_count} complete", True, TEXT_COLOR)
        surf.blit(progress, (10, y_offset))

    def handle_input(self, event) -> bool:
        """
        Handle input events.

        Returns:
            True if should quit to profile select, False otherwise
        """
        if event.type == pygame.KEYDOWN:
            # If showing message, handle progressive reveal
            if self.phase == "showing_message":
                # Check if text reveal is complete
                msg = (self.message or "").strip()
                max_w = int(self.BASE_W * 0.8) - 220
                if not self.speaker_npc:
                    max_w = int(self.BASE_W * 0.8) - 40

                lines = self._wrap_text(self.font, msg, max_w)
                lines = lines[:4]
                full_text = '\n'.join(lines)

                if self.text_reveal_progress < len(full_text):
                    # Text still revealing - complete it instantly
                    self.text_reveal_progress = len(full_text)
                else:
                    # Text fully revealed - dismiss dialogue
                    self.message = ""
                    self.speaker_npc = None
                    self.text_reveal_progress = 0
                    self.phase = self.previous_phase

                return False

            # ESC handling - context-sensitive
            if event.key == pygame.K_ESCAPE:
                if self.phase == "explore":
                    # Save and quit to profile select
                    self._save_state()
                    return True
                else:
                    # Close menu and return to explore
                    self.phase = "explore"
                    self.selected_char = None
                    self.selected_item = None
                    return False

            # Enter key handling - context-sensitive
            elif event.key == pygame.K_RETURN or event.key == pygame.K_KP_ENTER:
                if self.phase == "explore":
                    # Try to enter battle or open menu
                    trigger = self._get_trigger_at_pos(*self.player_pos)
                    if trigger and self._is_trigger_available(trigger):
                        self._enter_battle(trigger)
                    else:
                        # Open main menu
                        self.phase = "menu"
                        self.menu_index = 0

                elif self.phase == "menu":
                    # Select menu option
                    self._handle_menu_select()

                elif self.phase == "char_select_item":
                    # Character selected for Item menu
                    self._handle_char_select_for_item()

                elif self.phase == "char_select_magic":
                    # Character selected for Magic menu
                    self._handle_char_select_for_magic()

                elif self.phase == "char_select_status":
                    # Character selected for Status screen
                    self._handle_char_select_for_status()

                elif self.phase == "item_action_select":
                    # Action selected (Use/Equip/Give/Drop) - now select character
                    self._handle_item_action_select()

                elif self.phase == "char_select_for_item_action":
                    # Character selected for item action
                    self._handle_char_for_item_action()

                elif self.phase == "equip_weapon_select":
                    # Weapon selected from equip menu
                    self._handle_equip_weapon_select()

                elif self.phase == "item_menu":
                    # Item selected for Use action
                    self._handle_item_menu_use()

                elif self.phase == "item_menu_give":
                    # Item selected for Give action
                    self._handle_item_menu_give()

                elif self.phase == "item_menu_drop":
                    # Item selected for Drop action
                    self._handle_item_menu_drop()

                elif self.phase == "item_action":
                    # Action selected (Use/Give/Drop/Equip) - OLD FLOW, keeping for backwards compat
                    self._handle_item_action()

                elif self.phase == "spell_select":
                    # Spell selected
                    self._handle_spell_select()

                elif self.phase == "give_target":
                    # Target character selected for Give action
                    self._handle_give_target()

            # Arrow key handling - context-sensitive
            elif event.key == pygame.K_UP:
                if self.phase == "explore":
                    self._try_move(0, -1)
                    self.last_move_time = pygame.time.get_ticks()  # Prevent double-step
                elif self.phase == "menu":
                    self.menu_index = (self.menu_index - 1) % len(self.MAIN_MENU_ITEMS)
                elif self.phase in ("char_select_item", "char_select_magic", "char_select_status", "give_target", "char_select_for_item_action"):
                    self.char_index = (self.char_index - 1) % max(1, len(self.profile_units))
                elif self.phase in ("item_menu", "item_menu_give", "item_menu_drop"):
                    char = self.selected_char
                    if char:
                        inv_len = len(getattr(char, "inventory", []))
                        if inv_len > 0:
                            self.item_index = (self.item_index - 1) % inv_len
                elif self.phase == "item_action_select":
                    self.menu_index = (self.menu_index - 1) % 4  # Use/Equip/Give/Drop
                elif self.phase == "equip_weapon_select":
                    if self.equip_weapon_options:
                        self.item_index = (self.item_index - 1) % len(self.equip_weapon_options)
                elif self.phase == "item_action":
                    self.menu_index = (self.menu_index - 1) % 4  # Use/Give/Drop/Equip
                elif self.phase == "spell_select":
                    char = self.selected_char
                    if char:
                        spell_len = len(getattr(char, "spells", []))
                        if spell_len > 0:
                            self.item_index = (self.item_index - 1) % spell_len

            elif event.key == pygame.K_DOWN:
                if self.phase == "explore":
                    self._try_move(0, 1)
                    self.last_move_time = pygame.time.get_ticks()  # Prevent double-step
                elif self.phase == "menu":
                    self.menu_index = (self.menu_index + 1) % len(self.MAIN_MENU_ITEMS)
                elif self.phase in ("char_select_item", "char_select_magic", "char_select_status", "give_target", "char_select_for_item_action"):
                    self.char_index = (self.char_index + 1) % max(1, len(self.profile_units))
                elif self.phase in ("item_menu", "item_menu_give", "item_menu_drop"):
                    char = self.selected_char
                    if char:
                        inv_len = len(getattr(char, "inventory", []))
                        if inv_len > 0:
                            self.item_index = (self.item_index + 1) % inv_len
                elif self.phase == "item_action_select":
                    self.menu_index = (self.menu_index + 1) % 4  # Use/Equip/Give/Drop
                elif self.phase == "equip_weapon_select":
                    if self.equip_weapon_options:
                        self.item_index = (self.item_index + 1) % len(self.equip_weapon_options)
                elif self.phase == "item_action":
                    self.menu_index = (self.menu_index + 1) % 4  # Use/Give/Drop/Equip
                elif self.phase == "spell_select":
                    char = self.selected_char
                    if char:
                        spell_len = len(getattr(char, "spells", []))
                        if spell_len > 0:
                            self.item_index = (self.item_index + 1) % spell_len

            elif event.key == pygame.K_LEFT:
                if self.phase == "explore":
                    self._try_move(-1, 0)
                    self.last_move_time = pygame.time.get_ticks()  # Prevent double-step

            elif event.key == pygame.K_RIGHT:
                if self.phase == "explore":
                    self._try_move(1, 0)
                    self.last_move_time = pygame.time.get_ticks()  # Prevent double-step

        return False

    def _try_move(self, dx: int, dy: int):
        """Try to move player in direction"""
        # Update facing direction
        self.facing = (dx, dy)

        new_x = self.player_pos[0] + dx
        new_y = self.player_pos[1] + dy

        # Check bounds
        if not in_bounds(self.cols, self.rows, new_x, new_y):
            return

        # Check if NPC is blocking the tile
        for npc in self.npcs:
            if npc.get("x") == new_x and npc.get("y") == new_y:
                return  # Can't move onto NPC tile

        # Check terrain passability (player is on foot = ground movement mode)
        player_modes = {"ground"}  # Overworld player moves on foot
        if not self.grid.can_enter(player_modes, new_x, new_y):
            return  # Can't walk through walls, mountains, deep water, etc.

        # Update position
        self.player_pos = (new_x, new_y)

        # Check for area transition
        transition = self._get_transition_at_pos(new_x, new_y)
        if transition:
            target_area = transition["target_area"]
            target_pos = tuple(transition["target_pos"])
            self._transition_to_area(target_area, target_pos)

    def _handle_continuous_movement(self):
        """Handle continuous movement while arrow keys are held."""
        if self.phase != "explore":
            return

        # Check if enough time has passed since last move
        current_time = pygame.time.get_ticks()
        if current_time - self.last_move_time < self.move_delay_ms:
            return

        # Check which keys are currently pressed
        keys = pygame.key.get_pressed()

        # Priority: only one direction at a time
        # Vertical has priority over horizontal
        if keys[pygame.K_UP]:
            self._try_move(0, -1)
            self.last_move_time = current_time
        elif keys[pygame.K_DOWN]:
            self._try_move(0, 1)
            self.last_move_time = current_time
        elif keys[pygame.K_LEFT]:
            self._try_move(-1, 0)
            self.last_move_time = current_time
        elif keys[pygame.K_RIGHT]:
            self._try_move(1, 0)
            self.last_move_time = current_time

    def _enter_battle(self, trigger: dict):
        """Enter a battle"""
        map_file = trigger["map_file"]

        # Create battle scene
        battle = BattleScene(map_name=map_file)
        battle.profile = self.profile

        # Use existing blue_override_units mechanism to pass roster
        from ..engine.state import start_battle
        gs = start_battle(map_file, blue_override_units=self.profile_units)
        battle.apply_loaded_snapshot(map_file, gs)

        # Run battle and get result
        result = battle.run()

        # Handle result
        if result == "victory":
            # Mark battle complete
            self.accomplished[trigger["id"]] = True

            # Get updated roster from battle
            self.profile_units = [u for u in battle.gs.units if u.team == "blue"]

            # Reload NPCs (new NPCs may appear based on accomplished battles)
            self.npcs = self._load_npcs_with_prerequisites()

            # Save state (no auto-heal - player must visit priest)
            self._save_state()

        elif result == "defeat":
            # Get roster (already revived by battle scene)
            self.profile_units = [u for u in battle.gs.units if u.team == "blue"]

            # Save state (battle not marked accomplished, can retry)
            # Note: Units are revived but not healed - player must visit priest
            self._save_state()

        # result == "quit" - just return to overworld without saving

    # ==================== MENU HANDLERS ====================

    def _show_message(self, msg: str, speaker_npc: dict = None):
        """
        Show a message in the message box - persists until key press.

        Args:
            msg: The dialogue text to display
            speaker_npc: Optional NPC dict with 'name' and 'sprite' keys for portrait
        """
        self.message = msg
        self.speaker_npc = speaker_npc  # Store for draw_message_box to access
        self.previous_phase = self.phase
        self.phase = "showing_message"
        self.text_reveal_progress = 0  # Reset typewriter animation
        self.text_reveal_speed = 2  # Characters per frame (medium speed)

    def _handle_menu_select(self):
        """Handle main menu selection"""
        selected = self.MAIN_MENU_ITEMS[self.menu_index]

        if selected == "Item":
            # Open item action menu (Use/Equip/Give/Drop)
            self.phase = "item_action_select"
            self.menu_index = 0
            self.selected_item_action = None
        elif selected == "Magic":
            # Open character select for magic
            self.phase = "char_select_magic"
            self.char_index = 0
        elif selected == "Status":
            # Open character select for status
            self.phase = "char_select_status"
            self.char_index = 0
        elif selected == "Search" or selected == "Talk":
            # Execute search/talk
            self._handle_search_or_talk()
            # Note: phase is already set by _show_message() in _handle_search_or_talk()

    def _handle_char_select_for_item(self):
        """Character selected - show their item menu"""
        if not self.profile_units:
            return

        self.selected_char = self.profile_units[self.char_index]
        inventory = getattr(self.selected_char, "inventory", [])

        if not inventory:
            # No items
            self._show_message(f"{self.selected_char.name} has no items.")
            self.previous_phase = "explore"
            return

        self.phase = "item_menu"
        self.item_index = 0

    def _handle_char_select_for_magic(self):
        """Character selected - show their spell menu"""
        if not self.profile_units:
            return

        self.selected_char = self.profile_units[self.char_index]
        spells = getattr(self.selected_char, "spells", [])

        if not spells:
            # No spells
            self._show_message(f"{self.selected_char.name} has no magic.")
            self.previous_phase = "explore"
            return

        self.phase = "spell_select"
        self.item_index = 0

    def _handle_char_select_for_status(self):
        """Character selected - show their status screen"""
        if not self.profile_units:
            return

        self.selected_char = self.profile_units[self.char_index]
        self.phase = "status"

    def _handle_item_select(self):
        """Item selected from inventory - show action menu"""
        if not self.selected_char:
            return

        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            return

        self.selected_item = inventory[self.item_index]
        self.phase = "item_action"
        self.menu_index = 0

    def _handle_item_action(self):
        """Handle Use/Give/Drop/Equip/Unequip action"""
        # Build same action list as draw function
        from ..engine.items import get_item_profile
        prof = get_item_profile(self.selected_item)
        is_weapon = prof.get("type") == "weapon"
        is_equipped = (self.selected_item == getattr(self.selected_char, "equipped_weapon", None))

        actions = ["Use", "Give", "Drop"]
        if is_weapon:
            if is_equipped:
                actions.append("Unequip")
            else:
                actions.append("Equip")

        action = actions[self.menu_index]

        if action == "Use":
            self._use_item()
        elif action == "Give":
            # Open character select for give target
            self.phase = "give_target"
            self.char_index = 0
        elif action == "Drop":
            self._drop_item()
        elif action == "Equip" or action == "Unequip":
            self._equip_item()

    def _handle_spell_select(self):
        """Spell selected - cast it"""
        if not self.selected_char:
            return

        spells = getattr(self.selected_char, "spells", [])
        if not spells:
            return

        spell_key = spells[self.item_index]
        self._cast_spell(spell_key)
        self.phase = "explore"

    def _handle_give_target(self):
        """Target selected for Give action"""
        if not self.selected_item or self.char_index >= len(self.profile_units):
            self.phase = "explore"
            return

        target = self.profile_units[self.char_index]
        self._give_item(target)
        self.phase = "explore"

    def _handle_item_action_select(self):
        """Handle selection of Use/Equip/Give/Drop action"""
        actions = ["Use", "Equip", "Give", "Drop"]
        self.selected_item_action = actions[self.menu_index]

        # Now select character for this action
        self.phase = "char_select_for_item_action"
        self.char_index = 0

    def _handle_char_for_item_action(self):
        """Character selected for item action"""
        if not self.profile_units:
            self.phase = "explore"
            return

        self.selected_char = self.profile_units[self.char_index]

        # Route based on selected action
        if self.selected_item_action == "Equip":
            self._show_equip_weapon_menu()
        elif self.selected_item_action == "Use":
            self._show_use_item_menu()
        elif self.selected_item_action == "Give":
            self._show_give_item_menu()
        elif self.selected_item_action == "Drop":
            self._show_drop_item_menu()

    def _show_equip_weapon_menu(self):
        """Show weapon selection menu for equipping"""
        from ..engine.items import get_item_profile

        # Get all weapons in character's inventory
        inventory = getattr(self.selected_char, "inventory", [])
        weapons = []
        for item_key in inventory:
            prof = get_item_profile(item_key)
            if prof.get("type") == "weapon":
                weapons.append(item_key)

        # Add "None" option to unequip
        self.equip_weapon_options = weapons + ["None"]

        if not self.equip_weapon_options or self.equip_weapon_options == ["None"]:
            self._show_message(f"{self.selected_char.name} has no weapons to equip.")
            self.previous_phase = "explore"
            return

        self.phase = "equip_weapon_select"
        self.item_index = 0

    def _show_use_item_menu(self):
        """Show item selection menu for using"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            self._show_message(f"{self.selected_char.name} has no items.")
            self.previous_phase = "explore"
            return

        self.phase = "item_menu"
        self.item_index = 0

    def _show_give_item_menu(self):
        """Show item selection menu for giving"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            self._show_message(f"{self.selected_char.name} has no items to give.")
            self.previous_phase = "explore"
            return

        self.phase = "item_menu_give"
        self.item_index = 0

    def _show_drop_item_menu(self):
        """Show item selection menu for dropping"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            self._show_message(f"{self.selected_char.name} has no items to drop.")
            self.previous_phase = "explore"
            return

        self.phase = "item_menu_drop"
        self.item_index = 0

    def _handle_equip_weapon_select(self):
        """Handle weapon selection from equip menu"""
        if not self.equip_weapon_options:
            self.phase = "explore"
            return

        selected = self.equip_weapon_options[self.item_index]

        if selected == "None":
            # Unequip
            from ..engine.equipment import unequip_weapon
            success, msg = unequip_weapon(self.selected_char)
            self._show_message(msg)
            self.previous_phase = "explore"
            self._save_state()
        else:
            # Equip weapon
            from ..engine.equipment import equip_weapon, get_stat_delta
            delta = get_stat_delta(self.selected_char, selected)
            success, msg = equip_weapon(self.selected_char, selected)

            # Enhanced message with stat deltas
            if success and delta:
                delta_parts = []
                for stat, change in delta.items():
                    if change > 0:
                        delta_parts.append(f"{stat.capitalize()} +{change}")
                    elif change < 0:
                        delta_parts.append(f"{stat.capitalize()} {change}")
                if delta_parts:
                    msg += f" ({', '.join(delta_parts)})"

            self._show_message(msg)
            self.previous_phase = "explore"
            self._save_state()

    def _handle_item_menu_use(self):
        """Handle item selection for Use action"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            return

        self.selected_item = inventory[self.item_index]
        self._use_item()

    def _handle_item_menu_give(self):
        """Handle item selection for Give action"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            return

        self.selected_item = inventory[self.item_index]
        # Now select target character
        self.phase = "give_target"
        self.char_index = 0

    def _handle_item_menu_drop(self):
        """Handle item selection for Drop action"""
        inventory = getattr(self.selected_char, "inventory", [])
        if not inventory:
            return

        self.selected_item = inventory[self.item_index]
        self._drop_item()

    def _handle_search_or_talk(self):
        """Handle Search or Talk action"""
        # Check if facing an NPC
        fx, fy = self.facing
        target_x = self.player_pos[0] + fx
        target_y = self.player_pos[1] + fy

        # Check for NPC at facing position
        npc = self._get_npc_at_pos(target_x, target_y)
        if npc:
            # Check NPC type
            if npc.get("recruitable"):
                self._handle_recruit_dialogue(npc)
            elif npc.get("type") == "priest":
                self._handle_priest_service(npc)
            else:
                # Normal dialogue
                self._show_message(npc.get('dialogue', 'Hello.'), speaker_npc=npc)
                self.previous_phase = "explore"  # Return to explore after message
        else:
            # Search (no speaker - system message)
            self._show_message("Will searched the area. Nothing was found.")
            self.previous_phase = "explore"  # Return to explore after message

    def _handle_recruit_dialogue(self, npc: dict):
        """Handle recruiting an NPC."""
        # Get roster info
        roster_name = npc.get("roster_name")
        roster_file = npc.get("roster_file", "roster.json")

        if not roster_name:
            self._show_message(f"{npc.get('name', 'NPC')} can't be recruited.", speaker_npc=npc)
            self.previous_phase = "explore"
            return

        # Load unit from roster
        unit = self._load_unit_from_roster(roster_name, roster_file)

        if not unit:
            self._show_message(f"Error: Could not find {roster_name} in {roster_file}.", speaker_npc=npc)
            self.previous_phase = "explore"
            return

        # Add to force
        self.profile_units.append(unit)

        # Mark as recruited
        npc_id = npc.get("id")
        if npc_id and npc_id not in self.recruited:
            self.recruited.append(npc_id)

        # Remove NPC from map
        if npc in self.npcs:
            self.npcs.remove(npc)

        # Show recruitment message
        self._show_message(f"{npc.get('name', 'NPC')} joined the Force!", speaker_npc=npc)
        self.previous_phase = "explore"

        # Save state
        self._save_state()

    def _handle_priest_service(self, npc: dict):
        """Handle priest healing service with dynamic gold costs."""
        # Calculate costs for each unit
        total_revival_cost = 0
        total_healing_cost = 0
        dead_units = []
        injured_units = []

        for u in self.profile_units:
            if not u.alive:
                dead_units.append(u)
                total_revival_cost += u.level * 10  # 10 gold per level for revival
            elif u.hp < u.max_hp or u.mp < u.max_mp:
                injured_units.append(u)
                total_healing_cost += u.level * 5   # 5 gold per level for healing

        total_cost = total_revival_cost + total_healing_cost

        # Check if any healing is needed
        if total_cost == 0:
            self._show_message("Your force is in perfect health!", speaker_npc=npc)
            self.previous_phase = "explore"
            return

        # Build cost breakdown message
        cost_parts = []
        if dead_units:
            cost_parts.append(f"Revival ({len(dead_units)} units): {total_revival_cost}g")
        if injured_units:
            cost_parts.append(f"Healing ({len(injured_units)} units): {total_healing_cost}g")
        cost_breakdown = ", ".join(cost_parts)

        # Check if player has enough gold
        if self.gold < total_cost:
            self._show_message(f"Healing costs {total_cost} gold ({cost_breakdown}). You only have {self.gold} gold!", speaker_npc=npc)
            self.previous_phase = "explore"
            return

        # Deduct gold
        self.gold -= total_cost

        # Heal and revive party
        for u in self.profile_units:
            u.hp = u.max_hp
            u.mp = u.max_mp
            if not u.alive:
                u.alive = True

        self._show_message(f"The Priest blessed your party for {total_cost} gold! ({cost_breakdown})", speaker_npc=npc)
        self.previous_phase = "explore"
        self._save_state()

    # ==================== ITEM ACTIONS ====================

    def _use_item(self):
        """Use selected item"""
        from ..engine.items import get_item_profile

        if not self.selected_char or not self.selected_item:
            self.phase = "explore"
            return

        item_key = self.selected_item
        profile = get_item_profile(item_key)

        if not profile:
            self._show_message(f"{self.selected_char.name} used {item_key}. Nothing happened.")
            self.previous_phase = "explore"
            return

        kind = profile.get("kind", "")

        if kind == "heal":
            # Heal HP
            amount = int(profile.get("amount", 0))
            old_hp = self.selected_char.hp
            self.selected_char.hp = min(self.selected_char.max_hp, self.selected_char.hp + amount)
            healed = self.selected_char.hp - old_hp

            # Remove one from inventory
            inventory = getattr(self.selected_char, "inventory", [])
            if item_key in inventory:
                inventory.remove(item_key)

            from ..engine.items import get_item_name
            self._show_message(f"{self.selected_char.name} used {get_item_name(item_key)}. HP +{healed}!")
            self.previous_phase = "explore"
        else:
            self._show_message(f"{self.selected_char.name} used {item_key}. Nothing happened.")
            self.previous_phase = "explore"

        self._save_state()

    def _give_item(self, target: Unit):
        """Give item to another character"""
        if not self.selected_char or not self.selected_item or not target:
            return

        # Check if target inventory is full (max 40 items = 4 distinct x 10 each)
        target_inv = getattr(target, "inventory", [])
        if len(target_inv) >= 40:
            self._show_message(f"{target.name}'s inventory is full!")
            self.previous_phase = "explore"
            return

        # Remove from source
        source_inv = getattr(self.selected_char, "inventory", [])
        if self.selected_item in source_inv:
            source_inv.remove(self.selected_item)

            # Add to target
            if not hasattr(target, "inventory"):
                target.inventory = []
            target.inventory.append(self.selected_item)

            from ..engine.items import get_item_name
            self._show_message(f"{self.selected_char.name} gave {get_item_name(self.selected_item)} to {target.name}.")
            self.previous_phase = "explore"
            self._save_state()

    def _drop_item(self):
        """Drop selected item (delete from inventory)"""
        if not self.selected_char or not self.selected_item:
            self.phase = "explore"
            return

        inventory = getattr(self.selected_char, "inventory", [])
        if self.selected_item in inventory:
            inventory.remove(self.selected_item)

            from ..engine.items import get_item_name
            self._show_message(f"{self.selected_char.name} dropped {get_item_name(self.selected_item)}.")
            self.previous_phase = "explore"
            self._save_state()
        else:
            self.phase = "explore"

    def _equip_item(self):
        """Equip or unequip selected weapon"""
        from ..engine.equipment import can_equip_weapon, equip_weapon, unequip_weapon, get_stat_delta
        from ..engine.items import get_item_profile, get_item_name

        if not self.selected_char or not self.selected_item:
            self.phase = "explore"
            return

        prof = get_item_profile(self.selected_item)

        # Check if item is a weapon
        if prof.get("type") != "weapon":
            self._show_message("This item cannot be equipped.")
            self.previous_phase = "explore"
            return

        # Check if already equipped - if so, unequip
        if self.selected_char.equipped_weapon == self.selected_item:
            success, msg = unequip_weapon(self.selected_char)
            self._show_message(msg)
            self._save_state()
            self.previous_phase = "explore"
            return

        # Check class restrictions
        can_equip, reason = can_equip_weapon(self.selected_char, self.selected_item)
        if not can_equip:
            self._show_message(reason)
            self.previous_phase = "explore"
            return

        # Get stat preview
        delta = get_stat_delta(self.selected_char, self.selected_item)

        # Equip the weapon
        success, msg = equip_weapon(self.selected_char, self.selected_item)

        # Enhanced message with stat deltas
        if success and delta:
            delta_parts = []
            for stat, change in delta.items():
                if change > 0:
                    delta_parts.append(f"{stat.capitalize()} +{change}")
                elif change < 0:
                    delta_parts.append(f"{stat.capitalize()} {change}")

            if delta_parts:
                msg += f" ({', '.join(delta_parts)})"

        self._show_message(msg)
        self._save_state()
        self.previous_phase = "explore"

    def _cast_spell(self, spell_key: str):
        """Cast a spell in overworld"""
        from ..engine.magic import get_spell_profile, get_spell_name

        if not self.selected_char:
            return

        profile = get_spell_profile(spell_key)
        if not profile:
            self._show_message(f"{self.selected_char.name} tried to cast {spell_key}. Nothing happened.")
            self.previous_phase = "explore"
            return

        # Check MP cost
        mp_cost = int(profile.get("mp_cost", 0) or 0)
        if self.selected_char.mp < mp_cost:
            self._show_message(f"{self.selected_char.name} doesn't have enough MP!")
            self.previous_phase = "explore"
            return

        # Deduct MP
        self.selected_char.mp -= mp_cost

        target_type = profile.get("target", "ally")
        kind = profile.get("kind", "")

        if kind == "heal" and target_type == "ally":
            # Healing spell
            amount = int(profile.get("amount", 0) or 0)
            old_hp = self.selected_char.hp
            self.selected_char.hp = min(self.selected_char.max_hp, self.selected_char.hp + amount)
            healed = self.selected_char.hp - old_hp

            self._show_message(f"{self.selected_char.name} cast {get_spell_name(spell_key)}. HP +{healed}!")
            self.previous_phase = "explore"
            self._save_state()
        else:
            # Attack or other spells don't work in overworld
            self._show_message(f"{self.selected_char.name} cast {get_spell_name(spell_key)}. Nothing happened.")
            self.previous_phase = "explore"

    def _get_npc_at_pos(self, x: int, y: int) -> Optional[dict]:
        """Get NPC at position, if any"""
        for npc in self.npcs:
            if npc.get("x") == x and npc.get("y") == y:
                return npc
        return None

    # ==================== DRAWING ====================

    def draw(self):
        """Draw the overworld"""
        # Clear canvas
        self.canvas.fill(BLACK)

        # Create viewport surface
        viewport = self.canvas.subsurface(pygame.Rect(0, 0, self.view_w, self.view_h))
        viewport.fill(BLACK)

        # Draw layers
        self.draw_grid(viewport)
        self.draw_decor(viewport)
        self.draw_triggers(viewport)
        self.draw_npcs(viewport)
        self.draw_player(viewport)

        # Draw UI
        self.draw_ui(self.canvas)

        # Draw menus (overlay on top of everything)
        if self.phase == "menu":
            self.draw_main_menu(self.canvas)
        elif self.phase == "item_action_select":
            self.draw_item_action_select_menu(self.canvas)
        elif self.phase in ("char_select_item", "char_select_magic", "char_select_status", "give_target", "char_select_for_item_action"):
            self.draw_character_list(self.canvas)
        elif self.phase == "equip_weapon_select":
            self.draw_equip_weapon_menu(self.canvas)
        elif self.phase in ("item_menu", "item_menu_give", "item_menu_drop"):
            self.draw_item_menu(self.canvas)
        elif self.phase == "item_action":
            self.draw_item_action_menu(self.canvas)
        elif self.phase == "spell_select":
            self.draw_spell_menu(self.canvas)
        elif self.phase == "status":
            self.draw_status_screen(self.canvas)

        # Draw message box (on top of everything)
        self.draw_message_box(self.canvas)

        # Blit canvas to window
        self.window.blit(self.canvas, (0, 0))
        pygame.display.flip()

    def draw_message_box(self, surf):
        """Draw centered message box with speaker portrait and typewriter effect."""
        if self.phase != "showing_message":
            return

        msg = (self.message or "").strip()
        if not msg:
            return

        # Box dimensions (wider to fit portrait + text)
        box_w = int(self.BASE_W * 0.8)  # 80% width instead of 70%
        box_h = 200  # Taller to accommodate portrait
        box_x = (self.BASE_W - box_w) // 2
        box_y = (self.BASE_H - box_h) // 2

        # Deep blue styling
        bg = (28, 48, 96)
        border = (200, 220, 255)
        shadow = (0, 0, 0)
        portrait_border = (150, 170, 200)  # Slightly darker border for portrait

        # Draw shadow, then box with border
        pygame.draw.rect(surf, shadow, (box_x + 4, box_y + 4, box_w, box_h), border_radius=10)
        pygame.draw.rect(surf, bg, (box_x, box_y, box_w, box_h), border_radius=10)
        pygame.draw.rect(surf, border, (box_x, box_y, box_w, box_h), 3, border_radius=10)

        # Portrait box on left (if speaker NPC provided)
        portrait_size = 180
        portrait_x = box_x + 10
        portrait_y = box_y + 10

        if self.speaker_npc:
            # Portrait background and border
            portrait_rect = pygame.Rect(portrait_x, portrait_y, portrait_size, portrait_size)
            pygame.draw.rect(surf, (20, 35, 70), portrait_rect, border_radius=5)
            pygame.draw.rect(surf, portrait_border, portrait_rect, 2, border_radius=5)

            # Get and draw speaker sprite
            sprite_key = self.speaker_npc.get("sprite", "")
            if sprite_key:
                pair = self.char_images.get_pair(sprite_key)
                npc_sprite = pair.get("map") if pair else None
                if npc_sprite:
                    # Scale sprite to fit portrait box (with small padding)
                    scaled_sprite = pygame.transform.scale(npc_sprite, (portrait_size - 10, portrait_size - 10))
                    surf.blit(scaled_sprite, (portrait_x + 5, portrait_y + 5))

        # Text area (right of portrait, or full width if no portrait)
        if self.speaker_npc:
            text_x = portrait_x + portrait_size + 20  # 20px gap after portrait
            text_w = box_w - portrait_size - 40  # Remaining width minus padding
        else:
            text_x = box_x + 20
            text_w = box_w - 40

        # Word wrap the full message
        max_w = text_w
        lines = self._wrap_text(self.font, msg, max_w)
        lines = lines[:4]  # Up to 4 lines to fit taller box

        # Calculate revealed text based on animation progress
        full_text = '\n'.join(lines)
        revealed_chars = int(self.text_reveal_progress)

        # Build revealed text line by line
        char_count = 0
        revealed_lines = []
        for line in lines:
            if char_count + len(line) + 1 <= revealed_chars:  # +1 for newline
                revealed_lines.append(line)
                char_count += len(line) + 1
            elif char_count < revealed_chars:
                # Partial line reveal
                chars_to_show = revealed_chars - char_count
                revealed_lines.append(line[:chars_to_show])
                break
            else:
                break

        # Render revealed text
        text_y = box_y + 20
        for line in revealed_lines:
            if line:  # Don't render empty strings
                text_surf = self.font.render(line, True, WHITE)
                surf.blit(text_surf, (text_x, text_y))
            text_y += 30

        # Show hint if text is not fully revealed
        if revealed_chars < len(full_text):
            hint = "Hold any key to skip..."
            hint_surf = self.font.render(hint, True, (150, 150, 150))
            hint_x = box_x + box_w - hint_surf.get_width() - 15
            hint_y = box_y + box_h - 25
            surf.blit(hint_surf, (hint_x, hint_y))

    def _wrap_text(self, font, text, max_width):
        """Word wrap text to fit within max_width."""
        words = text.split()
        lines = []
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            test_surf = font.render(test_line, True, WHITE)

            if test_surf.get_width() <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]

        if current_line:
            lines.append(' '.join(current_line))

        return lines

    def _update_typewriter_animation(self):
        """Update typewriter text reveal animation."""
        if self.phase != "showing_message":
            return

        msg = (self.message or "").strip()
        if not msg:
            return

        # Word wrap to get full text length
        max_w = int(self.BASE_W * 0.8) - 220  # Box width - portrait - padding
        if not self.speaker_npc:
            max_w = int(self.BASE_W * 0.8) - 40

        lines = self._wrap_text(self.font, msg, max_w)
        lines = lines[:4]
        full_text = '\n'.join(lines)

        # Check if any key is held to skip animation
        keys = pygame.key.get_pressed()
        if any(keys):
            # Instantly complete reveal
            self.text_reveal_progress = len(full_text)
        else:
            # Advance reveal at normal speed
            if self.text_reveal_progress < len(full_text):
                self.text_reveal_progress += self.text_reveal_speed

    def draw_main_menu(self, surf):
        """Draw the main menu (Item/Magic/Status/Search)"""
        # Menu positioned in bottom-right
        menu_w = 200
        menu_h = len(self.MAIN_MENU_ITEMS) * 30 + 20
        menu_x = self.BASE_W - menu_w - 20
        menu_y = self.BASE_H - menu_h - 20

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Check if facing NPC to change "Search" to "Talk"
        fx, fy = self.facing
        target_x = self.player_pos[0] + fx
        target_y = self.player_pos[1] + fy
        npc = self._get_npc_at_pos(target_x, target_y)

        # Draw menu items
        for i, item in enumerate(self.MAIN_MENU_ITEMS):
            display_text = item
            if item == "Search" and npc:
                display_text = "Talk"

            y = menu_y + 10 + i * 30
            color = HIGHLIGHT if i == self.menu_index else TEXT_COLOR
            text = self.font_big.render(display_text, True, color)
            surf.blit(text, (menu_x + 10, y))

    def draw_character_list(self, surf):
        """Draw character selection list"""
        # Full-screen menu
        menu_w = 600
        menu_h = 500
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Title
        if self.phase == "char_select_item":
            title = "Select Character - Item"
        elif self.phase == "char_select_magic":
            title = "Select Character - Magic"
        elif self.phase == "char_select_status":
            title = "Select Character - Status"
        elif self.phase == "give_target":
            title = "Give to Whom?"
        elif self.phase == "char_select_for_item_action":
            action = self.selected_item_action or "Item"
            title = f"Select Character - {action}"
        else:
            title = "Select Character"

        title_text = self.font_big.render(title, True, HIGHLIGHT)
        surf.blit(title_text, (menu_x + 20, menu_y + 10))

        # Character list
        y_offset = menu_y + 50
        for i, unit in enumerate(self.profile_units):
            color = HIGHLIGHT if i == self.char_index else TEXT_COLOR
            if not unit.alive:
                color = (100, 100, 100)  # Gray for dead units

            # Name, Class, Level
            text = f"{unit.name} ({unit.class_name}) Lv.{unit.level}"
            char_text = self.font.render(text, True, color)
            surf.blit(char_text, (menu_x + 40, y_offset))

            # Show portrait next to selected character
            if i == self.char_index:
                pair = self.char_images.get_pair(unit.sprite)
                portrait = pair.get("battle") if pair else None
                if portrait:
                    # Scale down to fit
                    portrait_scaled = pygame.transform.smoothscale(portrait, (120, 120))
                    surf.blit(portrait_scaled, (menu_x + menu_w - 140, menu_y + 50))

            y_offset += 30

    def draw_item_menu(self, surf):
        """Draw item selection menu for selected character"""
        if not self.selected_char:
            return

        # Full-screen menu
        menu_w = 600
        menu_h = 500
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Title
        title_text = self.font_big.render(f"{self.selected_char.name} - Items", True, HIGHLIGHT)
        surf.blit(title_text, (menu_x + 20, menu_y + 10))

        # Item list
        inventory = getattr(self.selected_char, "inventory", [])
        from ..engine.items import get_item_name

        # Count items (unique items with counts)
        from collections import Counter
        item_counts = Counter(inventory)

        y_offset = menu_y + 50
        items_list = list(item_counts.items())

        for i, (item_key, count) in enumerate(items_list):
            # Check if weapon and if equipped
            from ..engine.items import get_item_profile
            prof = get_item_profile(item_key)
            is_weapon = prof.get("type") == "weapon"
            is_equipped = (item_key == getattr(self.selected_char, "equipped_weapon", None))

            if i == self.item_index:
                color = HIGHLIGHT
                # Show description or count
                desc_text = f"Count: {count}"
                desc = self.font.render(desc_text, True, TEXT_COLOR)
                surf.blit(desc, (menu_x + 300, y_offset))
            else:
                color = TEXT_COLOR

            # Add visual indicator prefix
            prefix = ""
            if is_weapon:
                prefix = "[E] " if is_equipped else "[W] "

            text = f"{prefix}{get_item_name(item_key)} x{count}"
            item_text = self.font.render(text, True, color)
            surf.blit(item_text, (menu_x + 40, y_offset))

            y_offset += 30

    def draw_item_action_menu(self, surf):
        """Draw Use/Give/Drop/Equip menu"""
        # Small menu in center
        menu_w = 200
        menu_h = 4 * 30 + 20
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Determine if selected item is a weapon and if it's equipped
        from ..engine.items import get_item_profile
        prof = get_item_profile(self.selected_item)
        is_weapon = prof.get("type") == "weapon"
        is_equipped = (self.selected_item == getattr(self.selected_char, "equipped_weapon", None))

        # Build action list
        actions = ["Use", "Give", "Drop"]
        if is_weapon:
            if is_equipped:
                actions.append("Unequip")
            else:
                actions.append("Equip")

        for i, action in enumerate(actions):
            y = menu_y + 10 + i * 30
            color = HIGHLIGHT if i == self.menu_index else TEXT_COLOR
            text = self.font_big.render(action, True, color)
            surf.blit(text, (menu_x + 10, y))

    def draw_item_action_select_menu(self, surf):
        """Draw Use/Equip/Give/Drop action selection menu"""
        # Small menu in center
        menu_w = 200
        menu_h = 4 * 30 + 20
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Title
        title_text = self.font_big.render("Item Action", True, HIGHLIGHT)
        surf.blit(title_text, (menu_x + 10, menu_y - 30))

        actions = ["Use", "Equip", "Give", "Drop"]
        for i, action in enumerate(actions):
            y = menu_y + 10 + i * 30
            color = HIGHLIGHT if i == self.menu_index else TEXT_COLOR
            text = self.font_big.render(action, True, color)
            surf.blit(text, (menu_x + 10, y))

    def draw_equip_weapon_menu(self, surf):
        """Draw weapon selection menu with stat comparison"""
        if not self.selected_char or not self.equip_weapon_options:
            return

        from ..engine.items import get_item_profile, get_item_name
        from ..engine.equipment import get_stat_delta

        # Full-screen menu
        menu_w = 600
        menu_h = 500
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Title
        title_text = self.font_big.render(f"{self.selected_char.name} - Equip Weapon", True, HIGHLIGHT)
        surf.blit(title_text, (menu_x + 20, menu_y + 10))

        # Current weapon display
        current_weapon = getattr(self.selected_char, "equipped_weapon", None)
        if current_weapon:
            current_name = get_item_name(current_weapon)
            current_text = self.font.render(f"Current: {current_name}", True, TEXT_COLOR)
            surf.blit(current_text, (menu_x + 20, menu_y + 40))

        # Weapon list with stat preview
        y_offset = menu_y + 70
        for i, weapon_key in enumerate(self.equip_weapon_options):
            is_selected = (i == self.item_index)
            is_equipped = (weapon_key == current_weapon)

            # Weapon name
            if weapon_key == "None":
                display_name = "None (Unequip)"
                color = HIGHLIGHT if is_selected else TEXT_COLOR
            else:
                prof = get_item_profile(weapon_key)
                display_name = prof.get("name", weapon_key)

                # Add [E] marker if equipped
                if is_equipped:
                    display_name = f"[E] {display_name}"

                color = HIGHLIGHT if is_selected else TEXT_COLOR

            weapon_text = self.font_big.render(display_name, True, color)
            surf.blit(weapon_text, (menu_x + 40, y_offset))

            # Show stat delta for selected weapon
            if is_selected:
                # Calculate stat delta
                delta = get_stat_delta(self.selected_char, weapon_key if weapon_key != "None" else None)

                # Display stat deltas to the right
                delta_x = menu_x + 300
                delta_y = y_offset
                for stat in ["attack", "defense", "agility", "move"]:
                    change = delta.get(stat, 0)
                    if change != 0:
                        if change > 0:
                            delta_text = f"{stat.capitalize()}: +{change}"
                            delta_color = (100, 255, 100)  # Green
                        else:
                            delta_text = f"{stat.capitalize()}: {change}"
                            delta_color = (255, 100, 100)  # Red

                        text = self.font.render(delta_text, True, delta_color)
                        surf.blit(text, (delta_x, delta_y))
                        delta_y += 20

            y_offset += 35

    def draw_spell_menu(self, surf):
        """Draw spell selection menu for selected character"""
        if not self.selected_char:
            return

        # Full-screen menu
        menu_w = 600
        menu_h = 500
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Title
        title_text = self.font_big.render(f"{self.selected_char.name} - Magic", True, HIGHLIGHT)
        surf.blit(title_text, (menu_x + 20, menu_y + 10))

        # Spell list
        spells = getattr(self.selected_char, "spells", [])
        from ..engine.magic import get_spell_name, get_spell_profile

        y_offset = menu_y + 50
        for i, spell_key in enumerate(spells):
            if i == self.item_index:
                color = HIGHLIGHT
                # Show MP cost
                profile = get_spell_profile(spell_key)
                mp_cost = int(profile.get("mp_cost", 0) or 0) if profile else 0
                desc_text = f"MP Cost: {mp_cost}"
                desc = self.font.render(desc_text, True, TEXT_COLOR)
                surf.blit(desc, (menu_x + 300, y_offset))
            else:
                color = TEXT_COLOR

            text = get_spell_name(spell_key)
            spell_text = self.font.render(text, True, color)
            surf.blit(spell_text, (menu_x + 40, y_offset))

            y_offset += 30

    def draw_status_screen(self, surf):
        """Draw full status screen for selected character"""
        if not self.selected_char:
            return

        unit = self.selected_char

        # Full-screen status
        menu_w = 700
        menu_h = 600
        menu_x = (self.BASE_W - menu_w) // 2
        menu_y = (self.BASE_H - menu_h) // 2

        # Background
        menu_rect = pygame.Rect(menu_x, menu_y, menu_w, menu_h)
        pygame.draw.rect(surf, UI_BG, menu_rect)
        pygame.draw.rect(surf, WHITE, menu_rect, 2)

        # Portrait (top-left quarter) - use map sprite since battle sprites may not exist
        pair = self.char_images.get_pair(unit.sprite)
        if pair:
            portrait = pair.get("map")
            if portrait:
                # Scale to fit in top-left quarter
                portrait_scaled = pygame.transform.smoothscale(portrait, (180, 180))
                surf.blit(portrait_scaled, (menu_x + 20, menu_y + 20))

        # Stats (top-right, in top half)
        stats_x = menu_x + 220
        stats_y = menu_y + 20

        # Name and Class
        name_text = self.font_big.render(f"{unit.name}", True, HIGHLIGHT)
        surf.blit(name_text, (stats_x, stats_y))
        stats_y += 30

        class_text = self.font.render(f"Class: {unit.class_name}", True, TEXT_COLOR)
        surf.blit(class_text, (stats_x, stats_y))
        stats_y += 25

        level_text = self.font.render(f"Level: {unit.level}", True, TEXT_COLOR)
        surf.blit(level_text, (stats_x, stats_y))
        stats_y += 25

        exp_text = self.font.render(f"EXP: {getattr(unit, 'exp', 0)}", True, TEXT_COLOR)
        surf.blit(exp_text, (stats_x, stats_y))
        stats_y += 30

        # HP/MP
        hp_text = self.font.render(f"HP: {unit.hp}/{unit.max_hp}", True, TEXT_COLOR)
        surf.blit(hp_text, (stats_x, stats_y))
        stats_y += 25

        mp_text = self.font.render(f"MP: {unit.mp}/{unit.max_mp}", True, TEXT_COLOR)
        surf.blit(mp_text, (stats_x, stats_y))
        stats_y += 30

        # Combat stats
        atk_text = self.font.render(f"Attack: {unit.attack}", True, TEXT_COLOR)
        surf.blit(atk_text, (stats_x, stats_y))
        stats_y += 25

        def_text = self.font.render(f"Defense: {unit.defense}", True, TEXT_COLOR)
        surf.blit(def_text, (stats_x, stats_y))
        stats_y += 25

        agi_text = self.font.render(f"Agility: {unit.agility}", True, TEXT_COLOR)
        surf.blit(agi_text, (stats_x, stats_y))
        stats_y += 25

        move_text = self.font.render(f"Move: {unit.move}", True, TEXT_COLOR)
        surf.blit(move_text, (stats_x, stats_y))
        stats_y += 30

        # Weapon (now using equipped_weapon)
        from ..engine.items import get_item_name
        weapon_name = get_item_name(getattr(unit, "equipped_weapon", None))
        weapon_text = self.font.render(f"Weapon: {weapon_name}", True, TEXT_COLOR)
        surf.blit(weapon_text, (stats_x, stats_y))

        # Items (middle-left area, below portrait)
        items_x = menu_x + 20
        items_y = menu_y + 220

        items_title = self.font_big.render("Items:", True, HIGHLIGHT)
        surf.blit(items_title, (items_x, items_y))
        items_y += 30

        inventory = getattr(unit, "inventory", [])
        from collections import Counter
        from ..engine.items import get_item_name, get_item_profile
        item_counts = Counter(inventory)

        for item_key, count in item_counts.items():
            # Check if weapon and if equipped
            prof = get_item_profile(item_key)
            is_weapon = prof.get("type") == "weapon"
            is_equipped = (item_key == getattr(unit, "equipped_weapon", None))

            # Build display string with markers
            prefix = ""
            if is_weapon:
                prefix = "[E] " if is_equipped else "[W] "

            item_text = self.font.render(f"{prefix}{get_item_name(item_key)} x{count}", True, TEXT_COLOR)
            surf.blit(item_text, (items_x, items_y))
            items_y += 25

        # Spells (bottom area, spanning width)
        spells_x = menu_x + 20
        spells_y = menu_y + 420

        spells_title = self.font_big.render("Spells:", True, HIGHLIGHT)
        surf.blit(spells_title, (spells_x, spells_y))
        spells_y += 30

        spells = getattr(unit, "spells", [])
        from ..engine.magic import get_spell_name

        # Display spells in two columns to save space
        spell_col2_x = spells_x + 250
        for i, spell_key in enumerate(spells):
            if i % 2 == 0:
                spell_text = self.font.render(get_spell_name(spell_key), True, TEXT_COLOR)
                surf.blit(spell_text, (spells_x, spells_y))
            else:
                spell_text = self.font.render(get_spell_name(spell_key), True, TEXT_COLOR)
                surf.blit(spell_text, (spell_col2_x, spells_y))
                spells_y += 25

    def run(self) -> str:
        """
        Run the overworld scene.

        Returns:
            "quit" when exiting to profile select
        """
        running = True

        while running:
            dt = self.clock.tick(60)  # Delta time in milliseconds

            # Handle continuous movement (BEFORE event processing)
            self._handle_continuous_movement()

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self._save_state()
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    self.BASE_W, self.BASE_H = event.w, event.h
                    self.view_w = self.BASE_W
                    self.view_h = self.BASE_H - self.UI_H
                    self.ui_y = self.view_h
                    self.canvas = pygame.Surface((self.BASE_W, self.BASE_H))
                else:
                    quit_to_select = self.handle_input(event)
                    if quit_to_select:
                        running = False

            # Update camera
            self.update_camera()

            # Update typewriter animation
            self._update_typewriter_animation()

            # Draw
            self.draw()

        return "quit"
