# Midnight Season 3: encounter data

Measured values behind the encounter files of The Worldcore (`config/encounters/60-the_worldcore_ptr/`), from PTR logs.
What each is for is in the general docs ([README.md](README.md)); open work is in
[its follow-ups](follow-ups/worldcore/README.md).

## Soaks

- **`max_players` holds** for Hardened Mote: 13 of 118 landings hit more than one player.
- **It is left out** for Energy Beam, Stellar Reordering and Writhing Madness, whose orbs can land together.

## Bursts from a player

Settled as [the scene's rules](replay-scene.md#source) say, over the stored pulls:

| Spell | Settled by | Named |
|---|---|---|
| Phantasmal Burst (Devour Soul ends) | Timing alone | 15 of 122. The rest are `unknown`: in those pulls fewer than 80% of the ends and hits pair up |

The marked player of Cosmic Collision, a soak, is named as its source.

## Stacks on a boss holder

Of the rules behind [burns-and-tanks.md](burns-and-tanks.md#the-holder-share): Cosmic Rip and Phantasmal Burst land on a
boss holder 14% of the time at most, and Bonecrumble Slam under 25% on 8 of 18 pulls.

## Burn windows

Forgewatcher Eccutus's Protocol: Forge Order is a stretch where the boss takes increased damage.

## The PTR logs

Behind [ptr-drafting.md](ptr-drafting.md), from the first two Heroic testing nights (`26GPx4n7ChL9K8Tp`,
`mzYRfPraFW94Xh2N`) and the two Mythic nights (`AycmtXxBFHk8V1Gz`, `1Pagt467ZL9Hjh8w`), build 12.2.0:

- **IDs.** Reports first had no zone and the journal's encounter IDs (3540 to 3543), then zone 60, "The Worldcore
  (PTR)", and IDs offset by 50000 (53540 to 53543).
- **Journal.** All four of the first bosses changed between builds 12.2.0.71269 and 12.2.0.71371. The raid is instance
  1327 with eight bosses; its ninth, Noctinaxx, is filed under The Gearhold (1328).
- **Boss flag.** Missing on the first night's report, even a day later; present on the second night's and the Mythic
  ones.
- **Names.** Azhemoth is logged as "Azerite Elemental". The Oracle's Phantasms are logged under a player's name.
- **Spell IDs.** On Azhemoth a dozen abilities differ from the journal; Keth'rezar's Abyssal Crush comes under 5 IDs.
- **Unit types.** Keth'rezar's Phantasmal Echo and Vixilath's Titanstrike Cannons are pets with no owner.
- **Odd pulls.** One Vixilath pull logged 11 players, the others 26. The Oracle's last two Mythic pulls on
  `1Pagt467ZL9Hjh8w` cast only melee.
- **Duplicates.** `4CfFta8Q9ABD1mhg` held the first 12 pulls of `26GPx4n7ChL9K8Tp`.
