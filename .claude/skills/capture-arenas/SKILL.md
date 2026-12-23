---
name: capture-arenas
description: Render or retune the replay's arena backgrounds from the game client with the patched wow.export copy, or make one for a new boss. Covers setup, writing a config/arenas file, measuring the floor's height, previews, the positions check, full renders, publishing and uploading. Use when the user asks for an arena background, floor art or map capture for a boss, to change how one looks, or to add backgrounds for a new raid.
---

# Capture arena backgrounds

`docs/arena-backgrounds/README.md` has the setup, every setting and the tuning order; the season's file beside it says how
each existing background was set. Read both first. The tool is `scripts/data/arena_capture/capture.py`.

Limits:

- Renders, dumps and the wow.export copy stay under `KHADBOT_DATA_DIR`. Images are
  never committed here: once the user has approved one, `capture.py publish` writes it to the private `KhadBot-Art`
  checkout and its hash into the background's file. Commit or push there only when asked, as here.
- Ask before uploading to a hosted bucket.
- Stop only the capture copy (`capture.py stop`), never the user's own wow.export.
- Fetching pulls to check positions spends WCL points: ask first, with an estimate.

## A change to one background

1. Edit its `config/arenas/` file and run `capture.py run <name> --preview`.
2. Open `small.png` and `check.png`. Compare with the previous run at true brightness; never brighten a preview to
   show it, or say that you did.
3. Repeat until it is right, show the user, then render full size without `--preview` (in the background).
4. Update the season's doc when the reason for a setting changed.

## A new boss

1. Find the client map, the floor (`uimap_id` of the positions) and the bounds of recorded positions. No pulls ingested:
   ask before fetching any.
2. Write the file from a room of the same raid. A PTR raid takes `product: wowxptr` under `map`.
3. Preview once with `dump_files` and `dump_groups` (or `dump_terrain`) pointing under `KHADBOT_DATA_DIR`; measure the
   floor under the positions and set `plane_z`, then `cam_z`. Remove the dump settings.
4. Check whether positions per phase stand on different ground: an arena that changes shape needs one file per shape,
   with `phases`.
5. Tune in the README's order, one change per preview, then add the boss to the season's doc.
