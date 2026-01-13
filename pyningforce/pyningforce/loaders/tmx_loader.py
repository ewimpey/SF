# pyningforce/loaders/tmx_loader.py
"""
TMX (Tiled Map Editor) file loader.
Converts Tiled maps to PyningForce internal format.
"""

import xml.etree.ElementTree as ET
import json
from typing import List, Dict, Any, Optional
from pathlib import Path


# Tiled flip/rotation flags
FLIPPED_HORIZONTALLY = 0x80000000
FLIPPED_VERTICALLY = 0x40000000
FLIPPED_DIAGONALLY = 0x20000000


def get_gid(tile_value: int) -> int:
    """
    Extract base GID from tile value, removing flip flags.

    Args:
        tile_value: Raw tile value from TMX (may include flip bits)

    Returns:
        Base GID without flip flags
    """
    return tile_value & ~(FLIPPED_HORIZONTALLY | FLIPPED_VERTICALLY | FLIPPED_DIAGONALLY)


def load_tsx_tileset(tsx_path: str) -> dict:
    """
    Load tileset metadata from TSX file.

    Args:
        tsx_path: Path to TSX file

    Returns:
        Dict with tileset metadata
    """
    tree = ET.parse(tsx_path)
    root = tree.getroot()

    image_elem = root.find("image")

    return {
        "tilewidth": int(root.get("tilewidth", "24")),
        "tileheight": int(root.get("tileheight", "24")),
        "tilecount": int(root.get("tilecount", "0")),
        "columns": int(root.get("columns", "0")),
        "image_source": image_elem.get("source") if image_elem is not None else "",
        "image_width": int(image_elem.get("width", "0")) if image_elem is not None else 0,
        "image_height": int(image_elem.get("height", "0")) if image_elem is not None else 0,
    }


def parse_tile_layer(layer_elem: ET.Element, mapping: dict, default_terrain: str = "P") -> List[List[str]]:
    """
    Parse tile layer data and convert GIDs to terrain codes.

    Args:
        layer_elem: XML layer element
        mapping: Dict mapping GID strings to terrain codes
        default_terrain: Default terrain for unmapped tiles

    Returns:
        2D list of terrain codes
    """
    data_elem = layer_elem.find("data")
    if data_elem is None:
        return []

    encoding = data_elem.get("encoding", "")
    if encoding != "csv":
        print(f"Warning: Unsupported encoding '{encoding}', only CSV is supported")
        return []

    # Parse CSV data
    csv_text = data_elem.text.strip()
    rows = []

    for line in csv_text.split('\n'):
        line = line.strip()
        if not line:
            continue

        # Parse GIDs from CSV
        gids = [int(v.strip()) for v in line.rstrip(',').split(',') if v.strip()]

        # Convert GIDs to terrain codes
        terrain_row = []
        for raw_gid in gids:
            # Remove flip flags
            gid = get_gid(raw_gid)

            # Look up terrain code
            terrain = mapping.get(str(gid), default_terrain)
            if terrain == default_terrain and str(gid) not in mapping:
                # Warn about unmapped tiles (but only once per unique GID)
                if not hasattr(parse_tile_layer, '_warned_gids'):
                    parse_tile_layer._warned_gids = set()
                if gid not in parse_tile_layer._warned_gids:
                    print(f"Warning: Unmapped tile GID {gid}, using default '{default_terrain}'")
                    parse_tile_layer._warned_gids.add(gid)

            terrain_row.append(terrain)

        rows.append(terrain_row)

    return rows


def load_tmx_map(tmx_path: str, mapping_path: str) -> dict:
    """
    Load TMX map and convert to PyningForce format.

    Args:
        tmx_path: Path to TMX file
        mapping_path: Path to tile mapping JSON

    Returns:
        Dict in PyningForce map format
    """
    # Load tile mapping
    with open(mapping_path, 'r') as f:
        mapping_data = json.load(f)

    # Parse TMX
    tree = ET.parse(tmx_path)
    root = tree.getroot()

    width = int(root.get("width", "0"))
    height = int(root.get("height", "0"))

    # Find tileset reference
    tileset_elem = root.find("tileset")
    tileset_name = None
    if tileset_elem is not None:
        tsx_source = tileset_elem.get("source", "")
        if tsx_source:
            # Extract tileset name from source (e.g., "sf1.1.tsx" -> "sf1.1")
            tileset_name = Path(tsx_source).stem

    # Get tile mapping for this tileset
    tile_mapping = mapping_data.get(tileset_name, {}) if tileset_name else {}
    default_terrain = tile_mapping.get("_default", "P")

    # Parse tile layer
    tiles = []
    for layer in root.findall("layer"):
        tiles = parse_tile_layer(layer, tile_mapping, default_terrain)
        break  # Only use first layer for now

    # Build result in PyningForce format
    result = {
        "w": width,
        "h": height,
        "tiles": tiles,
        "player_spawn": {"x": width // 2, "y": height // 2},  # Default spawn
        "battle_triggers": [],
        "decor": [],
        "transitions": [],
        "npcs": []
    }

    # TODO: Parse object layers for NPCs, spawn points, triggers

    return result
