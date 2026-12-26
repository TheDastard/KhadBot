// apps/web/src/components/replay/layers/kicks.ts
//
// Kicks: which casts were interrupted, and by whom.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const kicks = defineLayer({ id: "kicks", sections: ["kicks"], prepare: () => null, draw: {} });
