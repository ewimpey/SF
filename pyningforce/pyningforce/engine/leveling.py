# engine/leveling.py
EXP_TO_NEXT = 100
import random

MAX_LEVEL = 20

def level_up(unit, rng: random.Random | None = None) -> dict:
    """
    Apply ONE level-up using the unit.growth chances.
    Returns a dict of {stat: +amount} so you can log it later.
    """
    rng = rng or random
    if unit.level >= MAX_LEVEL:
        return {}

    unit.level += 1
    gains: dict[str, int] = {}

    growth = getattr(unit, "growth", {}) or {}

    def maybe(stat: str, apply_fn):
        p = float(growth.get(stat, 0.0) or 0.0)
        if p > 0 and rng.random() < p:
            apply_fn()
            gains[stat] = gains.get(stat, 0) + 1

    maybe("hp",      lambda: setattr(unit, "max_hp", unit.max_hp + 1))
    maybe("mp",      lambda: setattr(unit, "max_mp", unit.max_mp + 1))
    maybe("attack",  lambda: setattr(unit, "attack", unit.attack + 1))
    maybe("defense", lambda: setattr(unit, "defense", unit.defense + 1))
    maybe("agility", lambda: setattr(unit, "agility", unit.agility + 1))
    maybe("move",    lambda: setattr(unit, "move", unit.move + 1))

    # No auto-heal on level-up - units stay wounded
    # (Removed: unit.hp = unit.max_hp / unit.mp = unit.max_mp)

    # Check for spell learns at this level
    spell_learns = getattr(unit, "spell_learns", {}) or {}
    new_spells = spell_learns.get(unit.level, [])

    if new_spells:
        gains["spells_learned"] = []
        spell_families = getattr(unit, "spell_families", {})
        if not spell_families:
            spell_families = {}
            unit.spell_families = spell_families

        for spell_learn in new_spells:
            family = spell_learn.get("family")
            level = spell_learn.get("level")

            if not family or level is None:
                continue

            # Ensure family exists in spell_families
            if family not in spell_families:
                spell_families[family] = {"unlocked_levels": []}

            # Add level to unlocked_levels if not already there
            unlocked = spell_families[family].get("unlocked_levels", [])
            if level not in unlocked:
                unlocked.append(level)
                spell_families[family]["unlocked_levels"] = sorted(unlocked)
                gains["spells_learned"].append({"family": family, "level": level})

                # Backward compatibility: add to legacy spells list
                # For level 1, add "family" (e.g., "heal")
                # For level 2+, add "family2" (e.g., "heal2", "blaze2")
                if not hasattr(unit, "spells") or unit.spells is None:
                    unit.spells = []
                if level == 1:
                    spell_key = family
                else:
                    spell_key = f"{family}{level}"
                if spell_key not in unit.spells:
                    unit.spells.append(spell_key)

    return gains


def apply_start_level(unit, start_level: int, seed: int | None = None):
    """
    Bring a freshly created roster-based unit up to start_level by simulating
    level-ups from 1 -> start_level.
    """
    start_level = max(1, int(start_level))
    if start_level <= 1:
        unit.level = 1
        unit.exp = 0
        return

    rng = random.Random(seed) if seed is not None else random

    unit.level = 1
    unit.exp = 0
    for _ in range(start_level - 1):
        level_up(unit, rng=rng)



def grant_exp(unit, amount: int):
    """
    Returns (amount_granted, levelup_messages:list[str])
    """
    if amount <= 0:
        return 0, []
    unit.exp += int(amount)
    msgs = []
    while unit.exp >= EXP_TO_NEXT:
        unit.exp -= EXP_TO_NEXT
        # you likely already have level_up(unit) in leveling.py
        gains = level_up(unit)

        # Build stat gain message
        stat_gains = {k: v for k, v in gains.items() if k != "spells_learned"}
        if stat_gains:
            pretty = ", ".join(f"+{v} {k.upper()}" for k, v in stat_gains.items())
            msgs.append(f"{unit.name} reached Level {unit.level}! ({pretty})")
        else:
            msgs.append(f"{unit.name} reached Level {unit.level}!")

        # Build spell learn messages
        spells_learned = gains.get("spells_learned", [])
        for spell_info in spells_learned:
            family = spell_info.get("family", "")
            level = spell_info.get("level", 0)
            # Import here to avoid circular dependency
            from .magic import get_family_display_name
            display_name = get_family_display_name(family)
            msgs.append(f"{unit.name} learned {display_name} Level {level}!")

    return int(amount), msgs


def calculate_combat_exp(attacker_level: int, enemy_level: int, damage: int, is_kill: bool) -> int:
    """
    Calculate EXP for a combat action using Shining Force-style formula.

    Args:
        attacker_level: Level of the attacking unit
        enemy_level: Level of the target enemy
        damage: Damage dealt (0 for miss)
        is_kill: True if this attack killed the enemy

    Returns:
        EXP amount (1-50)

    Formula:
        - Miss (damage=0): 1 EXP flat
        - Kill: 45-50 EXP based on level difference
        - Non-lethal hit: 1-30 EXP based on damage dealt and level difference

    Level scaling:
        - Equal level: Full EXP
        - Higher level enemy: Bonus EXP (up to +50%)
        - Lower level enemy: Reduced EXP (down to ~10%)

    Damage scaling (non-lethal):
        - 1 damage: Minimum EXP (~level_factor * 5)
        - High damage: Higher EXP (scales with damage/10)

    Examples:
        - L5 vs L5, 1 dmg, not kill: ~5 EXP
        - L5 vs L5, 10 dmg, not kill: ~15-20 EXP
        - L5 vs L5, kill: 48 EXP
        - L5 vs L7, 1 dmg, not kill: ~8-10 EXP
        - L5 vs L3, 1 dmg, not kill: ~3 EXP
        - L10 vs L5, 1 dmg, not kill: ~2-3 EXP
    """
    # Miss always gives 1 EXP
    if damage <= 0:
        return 1

    # Calculate level factor (0.1 to 1.5 range)
    level_diff = enemy_level - attacker_level
    if level_diff >= 5:
        level_factor = 1.5  # Much higher level enemy
    elif level_diff >= 2:
        level_factor = 1.2  # Higher level enemy
    elif level_diff >= 0:
        level_factor = 1.0  # Equal or +1 level
    elif level_diff >= -2:
        level_factor = 0.7  # Slightly lower level
    elif level_diff >= -5:
        level_factor = 0.4  # Lower level enemy
    else:
        level_factor = 0.1  # Much lower level enemy

    # KILL: Always high EXP (45-50 range)
    if is_kill:
        base_kill_exp = 48
        kill_bonus = int(level_factor * 2)  # +0 to +3 based on level diff
        return min(50, base_kill_exp + kill_bonus)

    # NON-LETHAL HIT: Scale with damage and level
    # Base EXP from damage (1 dmg = ~5, 10 dmg = ~15, 20 dmg = ~25)
    damage_exp = min(5 + (damage * 1.5), 30)  # Cap at 30 for non-lethal

    # Apply level factor
    exp = int(damage_exp * level_factor)

    # Ensure minimum 1 EXP for any hit
    return max(1, min(30, exp))  # Non-lethal hits capped at 30


def calculate_heal_exp(hp_healed: int) -> int:
    """
    Calculate EXP for healing magic based on HP restored.

    Args:
        hp_healed: Amount of HP restored by the healing action

    Returns:
        EXP amount (10-50)

    Formula:
        EXP = HP_healed / 2
        Floor: 10 EXP (minimum reward for healing)
        Ceiling: 50 EXP (cap at max)

    Examples:
        - Heal 20 HP: 10 EXP
        - Heal 50 HP: 25 EXP
        - Heal 5 HP: 10 EXP (floored)
        - Heal 150 HP: 50 EXP (capped)
    """
    exp = int(hp_healed / 2)
    return max(10, min(50, exp))  # Clamp to 10-50 range

