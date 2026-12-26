// apps/web/src/components/replay/layers/tanks.ts
//
// Who each boss is on, and the tanks' stacks.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const tanks = defineLayer({ id: "tanks", sections: ["holds"], prepare: () => null, draw: {} });
