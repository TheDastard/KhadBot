# Midnight Season 3: arena backgrounds

How each background in `config/arenas/60-midnight_season_3/` was set, and what to change to get another result. The
settings are explained in [README.md](README.md#settings). Heights are world yards. All were rendered from the PTR
client (`product: wowxptr`); render them again from the live client once the raid is out.

## The Worldcore

Shared by the raid's rooms, all on map 3051:

- **The zone's sun** is on, unlike in Season 2's rooms, and the viewer shines it on indoor floors, which turns them pale
  and flat. `ambient.direct` is 0 in closed rooms and small where a room needs some fill.
- **Lights from other rooms.** The central machinery's lights reach up to 300 yards and shine through walls.
  `max_reach` leaves them out where they wash a room's own colours away (60 to 120).
- **Flat effects.** Fog sheets, glow planes and ground markers draw as pale shapes from above; each file's
  `skip_models` lists its own.

### Azhemoth

Cave floor at 200. The crystals look lit but carry no light, so `glow` gives them a gold one. Four kinds of building are
skipped: three kinds of hanging ceiling rock, and the 270-yard crystal (7197590) that leans in over the room, which the
cut would slice open and show hollow. The outline is a circle with a soft edge, so the cave fades out.

### Keth'rezar, Oblivion's Grasp

Floor at 23. The violet comes from the zone's own room light (`ambient`); the blue crystal and the light strips are the
only strong lights. No outline: the rings around the pit fill the frame.

### Forgewatcher Eccutus

Floor at -29 under a low ceiling: a `cam_z` above 4 shows the ceiling instead of the room, so the walls are cut low
and a soft circle fades them out. The blue floor comes from `ambient`, the gold from the forge's lights.

### Vixilath

Floor at -29. The one room that keeps some sun (0.35), for its warm gold. The bounds are longer than the fight so that
both ends of the hall show. The black beside the middle platform is empty in the client.

### The Oracle and Gemellus Prime

Two mirrored platforms on one floor (2709), at -50, with the same settings apart from the fade's colour: the amber,
blue and purple are the rooms' own lights, so keep `ambient` low (0.45) and `max_reach` at 60 or the two look alike.
`depth_fade` starts below the platform and darkens the machinery under it.

### Echo of Archaedas

Floor at 24. Two models (8487645, 8557973) draw a lavender ring over the floor and are skipped. `range` 1.3 lets the
wall lamps reach the floor. The soft circle keeps the side rooms.

### Xal'atath

Two backgrounds, one per floor. The replay picks by the floor a sample is on, so neither file names phases.

| File | Building | Floor |
|---|---|---|
| `53547-xalatath` | The whole platform and its walkway (7738563) | 2711 |
| `53547-xalatath_final_phase` | The broken platform of the last phase (7938666, `darkeclipse01`), about 1,240 yards higher | 2713 |

No pull has been recorded, so both floors, bounds and the positions are unchecked.

**The whole platform.** A round platform at 275.2 and a curved walkway around it at 283.7 to 290.7. The shared eye would
draw the walkway's outer edge 5 yards off; `eye_z` puts it 600 yards up, which leaves 1 yard at worst on the platform
and 2.3 on the walkway, and still shows the machinery around them. `room.outside` 0.4 dims that machinery so the
platform stands out.

**The final phase.** The round platform is at 1514 and the broken walkway floats up to 45 yards above it, so players on
the walkway would be drawn off; the shared eye is right for the platform. The void decals draw as white cards and are
skipped. The mist (7570152, 7570154, 7570155, 6885670) draws grey, so `tint_names` makes it blue. `ppy` is 14 because
the frame holds every broken piece and 16 would be over the viewer's largest surface. The outline only hides the sky's
hard edge on the left.

## The Gearhold

### Noctinaxx

Map 3086, floor at 103. Light shafts just outside the bounds draw across the platform and don't appear in `m2.json`,
which lists only models standing inside; they are skipped by name. `depth_fade` is a deep blue broken by `wisps`, the
mist the platform stands in; less mist: a lower `light`.
