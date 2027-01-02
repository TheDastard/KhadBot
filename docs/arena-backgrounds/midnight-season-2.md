# Midnight Season 2: arena backgrounds

How each background in `config/arenas/53-midnight_season_2/` was set, and what to change to get another result. The
settings are explained in [README.md](README.md#settings). Heights are world yards. The season has three raids, which
WarcraftLogs files under one zone, 53.

## The Venomous Abyss

Shared by the raid's rooms, all on map 3004:

- **Venom** has one look (`venom` and `post`), tuned on Ula'tek's pool: a warm green, its edge brightened over 5 yards
  and its light reaching 18 yards onto the stone. Change it in every file or rooms stop matching.
- **Fog** colours are the building's fog records for that room, darkened. The mist models are tinted blue with it.
- **Room outlines** cut the corridors into and out of a room. They lie on the image, so a change to `plane_z` or
  `bounds` needs a new outline; `unmasked.png` shows what one hides.
- `itk_fog` models are skipped everywhere: from above they draw as flat sheets.

### Nek'zali the Soulcoiler

Floor at 522, the most light sources of any room. `ambient` 0.7 keeps the hex candles' teal and the braziers' orange
apart; the candles are teal in the client, so don't tint them. Fog starts at the floor and stays faint (0.35).
Pool 85 belongs to the next room.

### The Twin Fangs

Floor at 468, in a pool. Three unnamed models are skipped: two flat ones that lie just above the pool and hide the
venom, and the corner spouts, which draw as solid yellow squares. The cut at 540 is above the channels the two falls
pour from; a lower one slices the falls in mid-air or opens the channels.

### Vash'nik the Malignant

Floor at 557. Judge coloured light here: blue fog, green venom and orange fire meet. Pools 18 and 59 belong to
neighbouring rooms.

### Entombed Sentinels

Floor at 458. The building's pool runs on under the walls, so `liquid_clip` is a box turned to the room's 30 degrees.
The cut at 489 is below the pipes and door roof: a higher one slices them into black fragments. It takes the outer pools'
walls too, so the outline follows the wall around the floor.

### The Lost Explorers

Floor at 452, over a chasm that is part of the picture: `bounds` reach well past the floor, and the fog starts at 420
so the chasm's walls fade into blue instead of black. The orb above the room and its arcs are skipped, since they hide
the floor. Deeper or lighter chasm: `depth_fade.range` and `strength`.

### Sszorak

Floor at 528. The venom streams are the room's main light; `tint_models` calms them to 0.7 and `limit` keeps the stone
beside them from burning out. Their outer ends stay bright.

### The Coiled Altar

Floor at 447. Its mist is tinted olive, since the other rooms' blue shows as a patch on the green pit.

### Ula'tek

Two backgrounds on one set of bounds, chosen by phase:

| File | Buildings | When |
|---|---|---|
| `3492-ulatek` | The whole platform (7549724) | Stage One, Stage Two and the intermission |
| `3492-ulatek_stage_three` | The four broken pieces (7549725, 7754172, 7754173, 7754174) | Stage Three, the encounter file's `p3` |

The client holds both platforms in the same place, so each file skips the other's buildings. Which one belongs to which
phase was settled by recorded positions per phase. A piece Circling Prey destroys during Stage Three still shows.

Both are orthographic: in Stage Two the raid also fights on the side walkways, at other heights than the platform. The
room light keeps a warm green cast (`ambient`). The waterfall is tinted to match the pool, since the viewer draws it too
bright. The statues' eyes sit above the cut, so `lift_models` brings them under it.

## The Tidebound Grotto

### Nymrissa Wavecaller

Map 2987, a flooded grotto with natural ground at 2.2; perspective error 0.03 yards or less for 95% of samples, 3.3 at
worst. The cave roof's eight buildings are skipped. The depth fade starts above the ground and covers it in blue, which
gives the underwater look; murloc braziers and glowing plants get `glow`.

## The Unbinding of Kith'ix

### Kith'ix

Map 3095, a cave with natural ground at 99.1. The ground is level where players stand (98.9 to 99.8 for 98% of
samples), so perspective is off by 0.03 yards or less for 95% of them, 1.8 at worst. Glowing hearts, orbs and mushrooms
carry no light of their own; `glow` gives them one. The red pools' edges are the client's ground texture.
The map also holds the tomb of Ula'tek (`12tr_ulatek_tomb01`), whose hanging pillars would cover both sides of the
platform; it is left out.
