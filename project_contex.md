# Project Context (Battle Engine – Current State)

## Project

A Python tactics/RPG built for kids and family, inspired heavily by
**Shining Force (Sega Genesis)**.

Design goals:

* Grid-based tactical combat
* Deterministic, readable systems
* Kid-friendly UX, but faithful to classic SRPG mechanics
* Battle-first development (no overworld yet)

---

## Current State (Working & Stable)

### Core Battle Loop

* Single battle map with:

  * Player-controlled **Blue team**
  * AI-controlled **Red team**
* Deterministic turn order
* Units move, attack, use items, cast spells, and end turns correctly

### Rendering & Camera

* Tile size is fixed in world-space (tiles do not scale when resizing window)
* Canvas is rendered at a fixed logical resolution and scaled to window
* Camera pans to keep cursor visible
* Large maps are supported via camera scrolling
* Movement / attack / spell ranges correctly respect camera offset

### Movement

* Movement range is highlighted
* Cursor preview shows ghost position
* Occupied tiles block movement
* AI cannot path *through* other units

### Attacking

* Attacks are **weapon-based**
* Range uses **Manhattan distance**
* Attack area (diamond) is highlighted when choosing Attack
* Valid targets are highlighted separately
* Unarmed units can still attack at Manhattan distance = 1

### Weapons

* Weapons are **data-driven** (`weapons.json`)
* Units reference weapons by key in `roster.json`
* Weapon profiles define:

  * Attack distances (`dists`)
  * Stat bonuses (`attack`, `defense`, `agility`, `move`)
  * Optional visual FX (`fx`)
* Weapon display name comes from data (not hardcoded)
* No weapon defaults to **Unarmed** (range 1, no bonuses)

### Items

* Items are **data-driven** (`items.json`)
* Units have per-unit inventories
* Duplicate items stack logically (e.g. *Medical Herb x2*)
* Item usage flow:

  1. Choose Item from menu
  2. Select which item from stacked list
  3. Select valid target(s)
  4. Item effect applies with animation + message sequencing
* Items can define:

  * Target rules
  * Effects
  * Optional visual FX (`fx`)

### Magic

* Spells are **data-driven** (`spells.json`)
* Supports:

  * Ally-targeting spells (e.g. Heal)
  * Enemy-targeting spells (e.g. Blaze)
* Spells consume MP
* Spell targeting UI mirrors Attack/Item targeting
* Spell effects are sequenced and animated
* Spells can define:

  * MP cost
  * Effect type (heal, damage, etc.)
  * Optional visual FX (`fx`)

### Visual Effects (FX System)

* FX are sprite-sheet based animations
* FX are lazy-loaded from `assets/render/effects`
* FX are data-driven and resolved in this order:

  * Spell FX
  * Item FX
  * Weapon FX
  * Character FX
  * Fallback: `slash`
* Effects are centered on target tiles
* Effects play *before* damage/heal text appears
* Message box is hidden during FX playback to avoid overlap

### Inspect / Explore Mode

* Toggle with **Space**
* Cursor can freely explore the full map
* Enter on a unit opens Inspect
* Inspect panel shows:

  * Name & class
  * Weapon
  * HP / MP
  * Core stats
  * Items (stacked, pretty names)
  * Spells (pretty names)
* Inspect panel:

  * Uses a two-column layout
  * Is scrollable if content exceeds panel height
* ESC / Space exits Inspect / Explore back to battle

### Enemy AI (v1)

* Red team is AI-controlled
* AI behavior:

  1. If it can attack this turn, it does
  2. Otherwise, moves toward nearest enemy
  3. Attacks lowest-HP target when possible
  4. Otherwise waits
* AI movement is animated tile-by-tile
* AI respects blocked / occupied tiles

### Combat Messaging & Animation

* Actions are **sequenced**, not instantaneous:

  1. Announcement message
  2. FX animation
  3. Effect resolution (damage/heal)
  4. Result message
  5. Exhausted message if applicable
* Messages display in a **centered, blue, retro-style dialog box**
* Message box only appears during `attack_anim` phase

---

## Current Architecture & Patterns

### GameState

* Holds authoritative battle state
* Key phases include:

  * `move_select`
  * `menu`
  * `item_select`
  * `spell_select`
  * `target_select`
  * `item_target_select`
  * `spell_target_select`
  * `attack_anim`
  * `ai_moving`
  * `ai_pause`
  * `explore`
  * `inspect`

### Separation of Concerns

* **Engine layer**

  * Game logic
  * AI planning
  * Pathfinding
  * Combat resolution math
* **Scene layer**

  * Input handling
  * Rendering
  * Camera
  * Animation timing
  * UX (menus, inspect panels, messages)

### Design Principles

* Data-driven where possible
* Lazy loading for assets
* Minimal rewrites
* Small, composable state transitions
* Deterministic outcomes (easy to debug)

---

## What Is Explicitly DONE

* Items (stacking, targeting, FX)
* Magic (ally & enemy spells)
* Weapon-based combat
* Character / weapon / spell FX resolution
* Camera panning & large-map support
* Inspect / explore UX
* AI turns & animation
* Retro message box UX

These should **not** be reworked unless necessary.

---

## Next Roadmap Options

### 1️⃣ Experience & Growth

* Gain XP for:

  * Attacking
  * Defeating enemies
* Level ups increase stats based on growth curves
* Growth should be data-driven per class

### 2️⃣ Spell Levels

* Multi-tier spells (Heal → Heal2, Blaze → Blaze2, etc.)
* Increased power and/or range
* Higher MP cost

### 3️⃣ Enemy Magic & Items

* Enemies can cast spells
* Enemies can use items
* AI chooses between attack / spell / item

---

## Out of Scope (For Now)

* World map / overworld
* Campaign progression
* Shops, equipment swapping
* Save/load
* Advanced AI behaviors
* Animation polish beyond sprite FX

---

## How GPT Should Work Next Session

When implementing new features:

1. Identify **where** it belongs (file + function)
2. Respect existing state machine & patterns
3. Propose the **smallest viable change**
4. Avoid rewrites
5. Prefer reuse of:

   * Targeting logic
   * Attack / spell / item sequencing
   * FX resolution
   * Inspect UI patterns
6. Provide test steps after changes

If context is missing, ask for:

* `battle.py`
* Engine actions
* GameState definition
* Data files (`weapons.json`, `items.json`, `spells.json`, `roster.json`)

---

## High-Level Roadmap (Battle v1.0)

Maps / UX polish
↓
Items & Magic ✅
↓
Experience / Growth
↓
Spell Levels
↓
Enemy Magic & Items
↓
Battle v1.0 Complete
