// apps/web/src/components/throughput/answer.tsx
//
// What a Throughput page opens with: one sentence and at most a line under it, both worded by the API.

"use client";

import type { Sentence } from "@/components/summary/queries";
import { Words } from "@/components/summary/words";

export function Sentences({ of: sentences }: { of: readonly Sentence[] }) {
  return sentences.map((s, i) => (
    <span key={i}>
      {i > 0 ? " " : null}
      <Words sentence={s} />
    </span>
  ));
}

export function Answer({ answer, detail }: { answer: Sentence; detail: readonly Sentence[] }) {
  return (
    <div className="flex flex-col gap-1" data-testid="throughput-answer">
      <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">
        <Words sentence={answer} headline />
      </h2>
      {detail.length > 0 ? (
        <p className="m-0 text-[15px] text-mut">
          <Sentences of={detail} />
        </p>
      ) : null}
    </div>
  );
}
