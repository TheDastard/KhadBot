// apps/web/src/components/replay/layers/placed.ts
//
// Spells the raid placed (docs/encounter/replay-placed.md): each known spot, a ring where its size is settled, and its
// time left where its length is. A cast with no spot gets no mark here, only its line in the feed; where its caster
// stood never stands in for it.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const placed = defineLayer({ id: "placed", sections: ["placed"], prepare: () => null, draw: {} });
