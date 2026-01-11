"""
Equipment system for managing weapon equipping, unequipping, and stat calculations.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Unit

from .items import get_item_profile


MAX_INVENTORY_SIZE = 4


def can_equip_weapon(unit: "Unit", weapon_key: str) -> tuple[bool, str]:
    """
    Check if unit can equip the given weapon.

    Args:
        unit: The unit attempting to equip
        weapon_key: The item key of the weapon

    Returns:
        (can_equip, reason) - True and empty string if allowed, False and reason if not
    """
    prof = get_item_profile(weapon_key)

    # Check if item is a weapon
    if prof.get("type") != "weapon":
        return False, "This item cannot be equipped."

    # Check class restrictions
    allowed = prof.get("allowed_classes", [])
    if allowed and unit.class_name not in allowed:
        weapon_name = prof.get("name", weapon_key)
        allowed_str = ", ".join(allowed)
        return False, f"{unit.name} cannot equip {weapon_name}. Only {allowed_str} can use this weapon."

    # Check if in inventory
    if weapon_key not in unit.inventory:
        weapon_name = prof.get("name", weapon_key)
        return False, f"{weapon_name} is not in {unit.name}'s inventory."

    return True, ""


def equip_weapon(unit: "Unit", weapon_key: str) -> tuple[bool, str]:
    """
    Equip a weapon from the unit's inventory.

    Args:
        unit: The unit equipping the weapon
        weapon_key: The item key of the weapon to equip

    Returns:
        (success, message) - True and success message, or False and error message
    """
    # Check if can equip
    can_equip, reason = can_equip_weapon(unit, weapon_key)
    if not can_equip:
        return False, reason

    # Equip the weapon
    unit.equipped_weapon = weapon_key

    # Recalculate stats with new weapon
    recalculate_stats(unit)

    prof = get_item_profile(weapon_key)
    weapon_name = prof.get("name", weapon_key)
    return True, f"{unit.name} equipped {weapon_name}!"


def unequip_weapon(unit: "Unit") -> tuple[bool, str]:
    """
    Unequip the unit's currently equipped weapon.

    Args:
        unit: The unit unequipping their weapon

    Returns:
        (success, message) - True and success message, or False if no weapon equipped
    """
    if not unit.equipped_weapon:
        return False, f"{unit.name} has no weapon equipped."

    prof = get_item_profile(unit.equipped_weapon)
    weapon_name = prof.get("name", unit.equipped_weapon)

    # Unequip
    unit.equipped_weapon = None

    # Reset stats to base (no weapon bonuses)
    recalculate_stats(unit)

    return True, f"{unit.name} unequipped {weapon_name}."


def get_stat_delta(unit: "Unit", weapon_key: str | None) -> dict[str, int]:
    """
    Calculate the stat changes from equipping a weapon (or unequipping if weapon_key is None).

    Args:
        unit: The unit
        weapon_key: The weapon to calculate deltas for, or None for unequip

    Returns:
        Dict mapping stat names to delta values (e.g., {"attack": +3, "defense": 0})
    """
    # Get current weapon bonuses
    current_bonuses = {"attack": 0, "defense": 0, "agility": 0, "move": 0}
    if unit.equipped_weapon:
        current_prof = get_item_profile(unit.equipped_weapon)
        current_bonuses = current_prof.get("bonuses", {})

    # Get new weapon bonuses
    new_bonuses = {"attack": 0, "defense": 0, "agility": 0, "move": 0}
    if weapon_key:
        new_prof = get_item_profile(weapon_key)
        new_bonuses = new_prof.get("bonuses", {})

    # Calculate deltas
    deltas = {}
    for stat in ["attack", "defense", "agility", "move"]:
        current = current_bonuses.get(stat, 0)
        new = new_bonuses.get(stat, 0)
        deltas[stat] = new - current

    return deltas


def recalculate_stats(unit: "Unit"):
    """
    Recalculate unit stats based on base stats + equipped weapon bonuses.

    Args:
        unit: The unit whose stats to recalculate
    """
    # Start with base stats (post-leveling, pre-equipment)
    unit.attack = unit.base_attack
    unit.defense = unit.base_defense
    unit.agility = unit.base_agility
    unit.move = unit.base_move

    # Add equipped weapon bonuses
    if unit.equipped_weapon:
        prof = get_item_profile(unit.equipped_weapon)
        bonuses = prof.get("bonuses", {})
        unit.attack += bonuses.get("attack", 0)
        unit.defense += bonuses.get("defense", 0)
        unit.agility += bonuses.get("agility", 0)
        unit.move += bonuses.get("move", 0)


def validate_inventory_limit(inventory: list[str]) -> bool:
    """
    Check if inventory respects the 4-item limit.

    Args:
        inventory: List of item keys

    Returns:
        True if valid (4 or fewer items), False otherwise
    """
    return len(inventory) <= MAX_INVENTORY_SIZE
