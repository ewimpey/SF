import pygame
from .scenes.battle import BattleScene

def run():
    pygame.init()
    try:
        scene = BattleScene()
        scene.run()
    finally:
        pygame.quit()
