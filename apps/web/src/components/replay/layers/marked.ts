// apps/web/src/components/replay/layers/marked.ts
//
// Players with a debuff that leads to something: what comes next, and when.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const marked = defineLayer({ id: "marked", sections: [], prepare: () => null, draw: {} });
