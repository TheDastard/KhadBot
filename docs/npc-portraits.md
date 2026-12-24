# NPC portraits

Round pictures of bosses and minions for the replay's markers, rendered from the game client: each creature through its
model's own portrait camera, the one the game draws unit portraits and the Dungeon Journal's minions with. Every
picture has a recipe in `config/portraits/<season>.yaml`, so anyone can render it again and change one thing.

The replay draws them by NPC game ID (`GET /v1/art/npcs`), on a near-black disc as wide as the
creature is on the floor, within limits: 44 to 80 px across for a boss, 28 to 40 for an add, the upper limit growing with
the zoom.
An NPC without one keeps a plain marker.

The images are Blizzard's art on the terms in [game-art.md](game-art.md#game-client-data-and-blizzards-terms) and never enter this repository.

## Rendering

It needs the setup of the [arena backgrounds](arena-backgrounds/README.md#setup) and uses the same wow.export copy.

    uv run python scripts/data/arena_capture/portraits.py 53-midnight_season_2
    uv run python scripts/data/arena_capture/portraits.py 53-midnight_season_2 --only nekzali ulatek

- Images land in `<data>/portraits/<season>/`: `<name>.png` (256 px, transparent) and `sheet.png`, every portrait large
  and at marker size. Judge the small one: it is what the replay shows.
- Opening the viewer takes about 40 s, then each creature takes about a second. Changing between arenas and portraits
  restarts it. If it closes during a run, it is started again for the creatures left.
- `uv run python scripts/data/arena_capture/capture.py stop` closes it.

## Publishing

    uv run python scripts/data/arena_capture/portraits.py 53-midnight_season_2 --publish

renders nothing: it writes the season's images as WebP to `portraits/<season>/` in the private `KhadBot-Art`, and their
SHA-256 into the file's `images` section. Commit both, each in its own repository. Then

    uv run python scripts/data/upload_portraits.py

stores them in the blob store the environment picks, as `art/npcs/<display_id>.webp` with an index the API reads. As for
the [arena backgrounds](arena-backgrounds/README.md#publishing), an image whose hash isn't the one in the file is
refused, and never listed.

## The shared look

A recipe needs only who it is; the camera and light come from `DEFAULTS` in
`scripts/data/arena_capture/portraits.py`:

- **Camera:** the model's portrait camera in the first frame of its standing animation, or the whole model when it has
  none.
- **Light:** shaded: a warm key light from the upper left, a dim cool fill, and a faint blue edge that keeps dark
  creatures apart from a dark disc.
- **Disc:** not part of the image. The sheet (`DISC`) and the replay (the `--portrait` token) draw the same near-black
  navy behind it, in both themes.

Change the shared look only for every portrait at once, and render them all again.

## Adding a creature

1. Find its look: `JournalEncounterCreature` and `JournalEncounterSection` name each creature of a fight with its
   display ID (`CreatureDisplayInfoID`, `IconCreatureDisplayInfoID`). `scripts/data/dump_journal.py` downloads both.
2. Find its NPC IDs in the actors of an ingested pull. One name can have several IDs, and the log's name can differ
   from the journal's (Vashnik, Vashnik the Malignant), so check the match. Leave `npc_ids` empty while no log has it.
3. Add `radius` when the client gives the creature a size: `OverrideSelectionRadius`, in yards, of its model in
   `CreatureModelData` (`ModelID` in `CreatureDisplayInfo`). Zero means none; leave it out.
4. Add `name`, `npc_ids` and `display_id`, render it with `--only`, and look at the sheet.
5. A model without a portrait camera (eggs, totems, props) is drawn whole, from the front and slightly above; set
   `zoom` for its size.
6. "nothing loaded" means the display has no model, only effects: set `icon_file` to its `PortraitTextureFileDataID` in
   `CreatureDisplayInfo`, the icon the game shows instead.
7. Compare the skin with the creature in game or with Blizzard's own render of that display ID; a wrong skin usually
   means a wrong display ID.

## Overrides

| Key | Effect | Use |
|---|---|---|
| `zoom` | Scales the field of view: under 1 is closer, over 1 shows more | A small head on a long neck (0.6 to 0.75); a mask or crest cut off (1.2 to 1.5) |
| `shift` | `[right, up]`: moves the frame, in halves of the image | A face off the middle, after `zoom` |
| `animation`, `time` | Animation ID and second to freeze | The standing pose hides the face |
| `light` | Any of `ambient`, `diffuse`, `dir`, `rim`, `spec`; the rest stay shared | A creature unreadable at marker size |

Say why in a comment when the reason isn't plain. wow.export draws no particle effects, so a ghost's glow is missing.
