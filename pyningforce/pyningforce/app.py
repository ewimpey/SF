import pygame
import sys

from .scenes.battle import BattleScene
from .scenes.profile_select import ProfileSelectScene
from .engine.saveio import load_profile


def run():
    pygame.init()
    try:
        map_name = sys.argv[1] if len(sys.argv) > 1 else "map01.json"

        # 1) Select profile
        profile = ProfileSelectScene().run()

        # 2) Create battle scene as usual
        scene = BattleScene(map_name=map_name)
        scene.profile = profile

        # 3) Try to load saved state for that profile
        try:
            profile_units, campaign, snap = load_profile(profile)
            if snap:
                loaded_map, loaded_gs = snap
                scene.apply_loaded_snapshot(loaded_map, loaded_gs)
            else:
                idx = int(campaign.get("chapter0_index", 0))
                idx = max(0, min(idx, len(CH0_MAPS)-1))
                map_to_play = CH0_MAPS[idx]
                gs = start_battle(map_to_play, blue_override_units=profile_units)
                scene.apply_loaded_snapshot(map_to_play, gs)

        except FileNotFoundError:
            # No save file yet for this profile -> start fresh
            pass

        # 4) Run battle
        scene.run()

    finally:
        pygame.quit()
