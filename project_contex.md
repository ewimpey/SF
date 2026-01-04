# Pyning Force — Project Context

## 1. High‑Level Vision

**Pyning Force** is a kid‑friendly, turn‑based tactical RPG inspired by the SNES classics Shining Force and Shining Force II. It is designed for **short play sessions**, **multiple child profiles**, and **incremental feature growth**.

Primary goals:

* Be *immediately playable* by kids (ages ~6–10)
* Support **short sessions** (save/load anytime, resume later)
* Emphasize **clear feedback**, forgiving difficulty, and fun progression
* Keep systems **simple, data‑driven**, and easy to extend

The game is currently in **Chapter 0: The Training Grounds**, which serves as both a tutorial and a testbed for core systems.

---

## 2. Current Gameplay Loop (As Implemented)

### Battle Gameplay

* Grid‑based, turn‑based combat
* Blue team (player) vs Red team (AI)
* Movement, attack, items, magic
* EXP + leveling during battle
* HP/MP persist during battle, heal between battles

### Campaign Flow (Current)

* Chapter 0 consists of **three battles**:

  * `map01.json`
  * `map02.json`
  * `map03.json`
* Player force persists across battles:

  * Levels, EXP, stats, inventory, spells
  * HP/MP restored between battles
* Battle completion unlocks the next battle

### Profiles & Saves

* Multiple profiles (one per child)
* Each profile has its own:

  * Persistent roster (blue units)
  * Campaign progress
  * Optional mid‑battle snapshot
* Save/load works across restarts
* Profiles can be switched in‑game

---

## 3. Current Architecture

### Core Modules

* **engine/**

  * `state.py` — `GameState`, `start_battle`, grid + unit orchestration
  * `actions.py` — movement, attacks, targeting, AI planning
  * `leveling.py` — EXP, level‑up rules
  * `items.py`, `weapons.py`, `magic.py` — data‑driven definitions
  * `saveio.py` — profile save/load, versioned JSON

* **scenes/**

  * `BattleScene` — main tactical combat scene
  * `ProfileSelectScene` — startup profile selection
  * (Planned) `OverworldScene`

* **content/**

  * `maps/*.json` — battle maps and (soon) overworld maps
  * `roster.json` — base unit templates

* **render/**

  * Tile rendering, sprites, FX, UI panels

### Scene Model

* Each scene manages its own input + draw loop
* Scenes may transition by returning intent (planned for overworld)
* BattleScene currently owns combat + UI + save/load hotkeys

---

## 4. Save / Profile Design (Current & Planned)

### Save File Structure (Conceptual)

```json
{
  "version": 1,
  "profile": "M",
  "campaign": {
    "chapter0_index": 1,
    "unlocked": [0, 1],
    "overworld": {
      "map": "overworld0.json",
      "x": 2,
      "y": 6
    }
  },
  "profile_roster": {
    "units": [ ... ]
  },
  "battle_snapshot": { ... }  // optional
}
```

Key rules:

* `campaign` **always exists**
* `battle_snapshot` exists **only if mid‑battle**
* Overworld saves should *not* create battle snapshots
* Save versioning + migration is required for future changes

---

## 5. Overworld (Planned, Minimal First Pass)

### Design Philosophy

The overworld is intentionally **small and simple**:

* No combat
* No AI
* No pathfinding
* No camera scrolling initially

Purpose:

* Serve as a hub between battles
* Unlock battles progressively
* Later host NPCs, shops, buildings

### Overworld Features (Initial)

* Small tile map (e.g. 12×8)
* Player icon moves on grid
* Stepping on a battle entrance triggers battle
* Locked entrances show a message
* After winning a battle, return to overworld

### Overworld Triggers

* Battle entrances
* (Later) NPC dialogue
* (Later) shops
* (Later) buildings / interiors

---

## 6. Requested / Planned Features (From the Kids 🙂)

### Magic Levels

* Spells can have tiers (Heal I, Heal II, etc.)
* Higher tiers cost more MP and are more powerful
* Can be implemented as:

  * separate spell keys, or
  * leveled spell profiles

### Enemy Magic

* Enemies can cast spells
* Uses the same spell system as players
* AI chooses spells based on range / utility

### Attacking Items

* Items that deal damage (e.g. *Blizzard Rock*)
* Uses item targeting logic (already exists)
* Item profile defines:

  * damage
  * FX
  * area (optional)

### Weapon Equipment

* Characters can equip/change weapons
* Weapon affects:

  * attack
  * FX
  * possibly range or special effects
* Initial implementation: weapon swap only between battles

### Adding Characters to the Force

* New characters unlocked after battles
* Added to profile roster
* Spawned in future battles
* Optional force size cap later

---

## 7. UX / Design Constraints

* Clear visual feedback is more important than realism
* Avoid overwhelming UI
* Prefer menus + popups over hidden hotkeys
* Systems should fail gracefully (no crashes from bad saves)
* Kids should never lose progress accidentally

---

## 8. Development Priorities (Next Steps)

### Phase 1 — Foundation for Overworld

1. Finalize save format (`campaign`, optional `battle_snapshot`)
2. Add save migration hook
3. Decouple startup flow from always starting a battle

### Phase 2 — Minimal Overworld

4. Implement `OverworldScene`
5. Add battle entrance triggers
6. Return to overworld after battle win

### Phase 3 — Fun Expansion

7. Enemy magic
8. Attacking items
9. Weapon equip screen
10. Character unlocks

### Phase 4 — Polish

11. Inspect popup refactor
12. Battle summary screens
13. Difficulty tuning

---

## 9. Guiding Principle

> **Keep it playable first.**
> Every new system should:
>
> * be optional
> * be data‑driven
> * make kids say “cool” more often than “huh?”

This document defines the current state and intent of Pyning Force and should be used as the primary reference for future development discussions.
