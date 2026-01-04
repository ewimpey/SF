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

    # after stat changes, refill (classic SRPG feel; you can change later)
    unit.hp = unit.max_hp
    unit.mp = unit.max_mp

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
        if gains:
            pretty = ", ".join(f"+{v} {k.upper()}" for k, v in gains.items())
            msgs.append(f"{unit.name} reached Level {unit.level}! ({pretty})")
        else:
            msgs.append(f"{unit.name} reached Level {unit.level}!")
    return int(amount), msgs

