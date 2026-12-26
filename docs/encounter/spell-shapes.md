# Spell shapes

Where the game data states a spell's cone angle, line width and range, and how far recorded hits agree with it.
`scripts/data/spell_shapes.py <raid folder>` prints them for a raid's encounter files. It reads the published game data
tables, not the installed client (DATA-8 in [game data decisions](../decisions/game-data.md)). What it found for a
season's spells is in that season's file ([Midnight Season 2](midnight-season-2.md#frontals)).

## Where a shape is stated

- **Angle and width:** `SpellTargetRestrictions.ConeDegrees` (the whole angle, not half) and `.Width`, in yards.
- **Range:** the radius of the spell's effects (`SpellEffect.EffectRadiusIndex` into `SpellRadius`). `SpellRange`,
  through `SpellMisc`, is how far the spell can be cast (0 or unlimited on a frontal), not how far it reaches.
- The spell that states them is often one the logged ability triggers (`SpellEffect.EffectTriggerSpell`).
- A spell that only creates an area trigger has its shape on the server: the tables state none.

## Checking a shape against the logs

- **Range:** the farthest hit from the caster. On the cones measured it sits at or just under the stated radius; a line
  can reach past its own.
- **Angle:** take a cast that hit two or more players and look for a cone of the stated angle, from the caster, that
  holds them all. It nearly always exists, whichever way the cone pointed.
- **Direction is a question of its own.** The caster's logged facing is not always the cone's direction: on some spells
  most hits lie outside a cone turned to it, some behind the caster. A stale sample is not why.

Which direction the replay draws a frontal in is in [replay-aims.md](replay-aims.md).
