// apps/web/src/components/replay/layers/feed.ts
//
// The utility feed: a line per utility cast, the only trace of a placed spell whose place isn't known.
// Not drawn yet: with no pass in `draw` it has no switch in the Layers tab.

import { defineLayer } from "./layer";

export const feed = defineLayer({ id: "feed", sections: ["utility", "grips", "dispels", "control", "placed"], prepare: () => null, draw: {} });
