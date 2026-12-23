// apps/web/src/components/pull/after-wipe-switch.tsx
//
// The "Include after the wipe" switch (`?full=1`): the deaths and events past the death cutoff too.

import { cn } from "@/lib/utils";

export function AfterWipeSwitch({ checked, onChange }: { checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <span className="ml-auto inline-flex min-h-10 items-center gap-2.5 text-sm">
      <span aria-hidden className="cursor-pointer text-mut" onClick={() => onChange(!checked)}>
        Include after the wipe
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label="Include after the wipe"
        onClick={() => onChange(!checked)}
        className={cn(
          "relative inline-block h-[22px] w-[38px] shrink-0 cursor-pointer rounded-sm",
          checked ? "bg-info" : "bg-s3 shadow-[inset_0_0_0_1px_var(--line)]",
        )}
      >
        <span
          aria-hidden
          className={cn(
            "absolute top-[3px] size-4 rounded-sm bg-white shadow-[0_1px_2px_rgba(0,0,0,.3)] transition-[left]",
            checked ? "left-[19px]" : "left-[3px]",
          )}
        />
      </button>
    </span>
  );
}
