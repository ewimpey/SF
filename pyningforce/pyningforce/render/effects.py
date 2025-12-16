import os
import pygame

# --- Effect metadata ---
# Keep this tiny and editable. If a name isn't listed, we use defaults.
EFFECTS_META = {
    "slash": {"cols": 3, "rows": 3, "frames": 8, "size": 128},
    "blaze": {"cols": 3, "rows": 3, "frames": 10, "size": 128},
    "heal":  {"cols": 3, "rows": 3, "frames": 10, "size": 128},
}

_DEFAULT_META = {"cols": 3, "rows": 3, "frames": 9, "size": 128}

# name -> list[Surface]
_CACHE: dict[str, list[pygame.Surface]] = {}


def clear_cache():
    """Call this if you hot-reload assets or restart battles and want fresh loads."""
    _CACHE.clear()


def _effects_dir() -> str:
    """
    Absolute path to pyningforce/assets/render/effects
    This file lives at pyningforce/render/effects.py
    """
    here = os.path.dirname(__file__)          # .../pyningforce/render
    pkg_root = os.path.dirname(here)          # .../pyningforce
    return os.path.join(pkg_root, "assets", "render", "effects")



def _sheet_path(name: str) -> str:
    return os.path.join(_effects_dir(), f"{name}.png")


def _load_sheet_frames(sheet: pygame.Surface, cols: int, rows: int, frames_to_use: int, out_size: int) -> list[pygame.Surface]:
    sw, sh = sheet.get_size()
    fw = sw // cols
    fh = sh // rows

    frames: list[pygame.Surface] = []
    for r in range(rows):
        for c in range(cols):
            rect = pygame.Rect(c * fw, r * fh, fw, fh)
            frame = sheet.subsurface(rect).copy()
            if (fw, fh) != (out_size, out_size):
                frame = pygame.transform.smoothscale(frame, (out_size, out_size))
            frames.append(frame)

    return frames[:frames_to_use]


def get_frames(name: str) -> list[pygame.Surface] | None:
    """
    Lazy-load and return frames for an effect name.
    Returns None if the png doesn't exist or can't be loaded.

    Important: pygame display mode should be set before this is called
    if you want convert_alpha() for performance.
    """
    if not name:
        return None

    if name in _CACHE:
        return _CACHE[name]

    meta = {**_DEFAULT_META, **EFFECTS_META.get(name, {})}
    path = _sheet_path(name)

    if not os.path.exists(path):
        # Don't crash if data references an effect that isn't present yet
        return None

    # convert_alpha() requires a display surface; safe to call after set_mode()
    sheet = pygame.image.load(path).convert_alpha()
    frames = _load_sheet_frames(
        sheet,
        cols=int(meta["cols"]),
        rows=int(meta["rows"]),
        frames_to_use=int(meta["frames"]),
        out_size=int(meta["size"]),
    )
    _CACHE[name] = frames
    return frames
