// apps/web/src/app/r/[code]/p/[fight]/[[...view]]/page.tsx
//
// Every page of a pull: Summary at /r/{code}/p/{fight}, the other tabs one segment down. One optional catch-all, so
// changing tab needs nothing from the server (docs/decisions/web-pull.md, WEB-75); components/pull/pull-view.tsx picks
// the page from the path.

import { PullView } from "@/components/pull/pull-view";

export default function PullPage() {
  return <PullView />;
}
