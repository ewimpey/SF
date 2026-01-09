import pygame
import sys

from .scenes.overworld import OverworldScene
from .scenes.profile_select import ProfileSelectScene


def run():
    pygame.init()
    try:
        # 1) Select profile
        profile = ProfileSelectScene().run()

        # 2) Launch overworld scene
        overworld = OverworldScene(profile=profile)
        overworld.run()

    finally:
        pygame.quit()
