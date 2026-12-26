// apps/web/src/components/replay/layers/casts.ts
//
// Enemy casts: a bar under each caster, its target and who it hit. Once drawn, it takes the place of marks.ts's rings.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const casts = defineLayer({ id: "casts", sections: ["casts"], prepare: () => null, draw: {} });
