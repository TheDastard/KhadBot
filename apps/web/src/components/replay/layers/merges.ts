// apps/web/src/components/replay/layers/merges.ts
//
// Merges: each player's count, and what two made by meeting.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const merges = defineLayer({ id: "merges", sections: ["merges"], prepare: () => null, draw: {} });
