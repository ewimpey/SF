import json
from importlib.resources import files
from typing import Dict, Any

def load_map_json(rel_path: str) -> Dict[str, Any]:
    """
    Load a map JSON bundled under pyningforce/content/maps/.
    Example rel_path: "map01.json"
    """
    p = files("pyningforce.content.maps").joinpath(rel_path)
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)
