# pyningforce/render/assets.py
import pygame
from importlib.resources import files

# Map terrain codes to filenames
TILE_FILENAMES = {
    "P": "plain.png",
    "F": "forest.png",
    "S": "shallow.png",
    "D": "deep.png",
    "W": "wall.png",
    "X": "void.png", 
    "I": "ice.png",
    "M": "mountain.png"  # optional
}

def _load_png(path):
    try:
        return pygame.image.load(path).convert()
    except Exception:
        return None

def load_tile_images(tile_size: int) -> dict:
    """
    Load tile images from package assets and scale to tile_size.
    Returns dict like {"P": Surface, ...} for those found.
    Missing files are simply not included.
    """
    out = {}
    base = files("pyningforce.assets.tiles")
    for code, fname in TILE_FILENAMES.items():
        p = base.joinpath(fname)
        try:
            with p.open("rb") as f:
                surf = pygame.image.load(f, fname).convert()
        except Exception:
            continue
        if surf.get_size() != (tile_size, tile_size):
            surf = pygame.transform.smoothscale(surf, (tile_size, tile_size))
        out[code] = surf
    return out

def load_character_images(map_size: int = 64, battle_size: int = 256):
    """
    Returns an object with .get_pair(key) -> {"map": Surface|None, "battle": Surface|None}
    Loads on demand and caches results. Gracefully handles missing files.
    """
    base = files("pyningforce.assets.characters")

    def _maybe_load(fname: str, target_size: int):
        p = base.joinpath(fname)
        try:
            with p.open("rb") as f:
                surf = pygame.image.load(f, fname).convert_alpha()
                if target_size:
                    surf = pygame.transform.smoothscale(surf, (target_size, target_size))
                return surf
        except Exception:
            return None

    class CharacterImages(dict):
        def __init__(self, map_sz: int, battle_sz: int):
            super().__init__()
            self.map_sz = map_sz
            self.battle_sz = battle_sz

        def get_pair(self, key: str):
            if not key:
                return {"map": None, "battle": None}
            if key in self:
                return self[key]
            mp = _maybe_load(f"{key}_map.png", self.map_sz)
            bt = _maybe_load(f"{key}_battle.png", self.battle_sz)
            pair = {"map": mp, "battle": bt}
            self[key] = pair
            return pair

    return CharacterImages(map_size, battle_size)