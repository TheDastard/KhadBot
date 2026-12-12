// apps/web/src/components/account/sign-out-everywhere-dialog.tsx
//
// The confirmation "Sign out everywhere" in the account menu asks for before it ends every session: the modal Dialog
// as an alert dialog, saying what signing out everywhere does, with Cancel (focused first, so Enter never confirms by
// accident) and a danger "Sign out everywhere". Escape or Cancel closes it; a click on the overlay does nothing, as an
// alert dialog needs an answer. While the request runs both buttons are disabled; a failed request leaves it open with
// a notice. The caller owns the request and where focus goes when it closes.

"use client";

import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

export interface SignOutEverywhereDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
  pending: boolean;
  failed: boolean;
  /** Where focus goes when the dialog closes; the default returns it to whatever opened it. */
  onCloseAutoFocus?: (event: Event) => void;
}

export function SignOutEverywhereDialog({
  open,
  onOpenChange,
  onConfirm,
  pending,
  failed,
  onCloseAutoFocus,
}: SignOutEverywhereDialogProps) {
  const cancel = useRef<HTMLButtonElement>(null);
  return (
    <Dialog open={open} onOpenChange={(next) => (pending && !next ? undefined : onOpenChange(next))}>
      <DialogContent
        role="alertdialog"
        data-testid="sign-out-everywhere-dialog"
        className="flex w-[400px] max-w-[calc(100vw-32px)] flex-col gap-3 p-5"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          cancel.current?.focus();
        }}
        onCloseAutoFocus={onCloseAutoFocus}
        onInteractOutside={(event) => event.preventDefault()}
      >
        <DialogTitle className="m-0 font-sans text-[15px] font-semibold">Sign out everywhere?</DialogTitle>
        <DialogDescription className="m-0 text-[13px] text-mut">
          You&rsquo;ll be signed out on every device, and KhadBot will forget your Warcraft Logs sign-in. Pulls loading
          with your Warcraft Logs account and logs you follow live stop until you sign in again.
        </DialogDescription>
        {failed ? (
          <p role="alert" className="m-0 text-xs text-bad">
            That didn&rsquo;t work. Try again.
          </p>
        ) : null}
        <div className="mt-1 flex justify-end gap-2">
          <DialogClose asChild>
            <Button ref={cancel} variant="secondary" disabled={pending}>
              Cancel
            </Button>
          </DialogClose>
          <Button variant="danger" onClick={onConfirm} disabled={pending}>
            Sign out everywhere
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
