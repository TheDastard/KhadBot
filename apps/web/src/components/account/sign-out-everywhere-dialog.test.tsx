import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SignOutEverywhereDialog, type SignOutEverywhereDialogProps } from "./sign-out-everywhere-dialog";

afterEach(cleanup);

function renderDialog(props: Partial<SignOutEverywhereDialogProps> = {}) {
  const handlers = { onOpenChange: vi.fn(), onConfirm: vi.fn() };
  render(<SignOutEverywhereDialog open pending={false} failed={false} {...handlers} {...props} />);
  return handlers;
}

describe("SignOutEverywhereDialog", () => {
  it("asks first, says what happens, and starts on Cancel", () => {
    renderDialog();
    const dialog = screen.getByRole("alertdialog", { name: "Sign out everywhere?" });
    expect(dialog.textContent).toContain("signed out on every device");
    expect(dialog.textContent).toContain("forget your Warcraft Logs sign-in");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("confirms only from its own button", () => {
    const { onConfirm, onOpenChange } = renderDialog();
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("Cancel and Escape close it without confirming", () => {
    const { onConfirm, onOpenChange } = renderDialog();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(onOpenChange.mock.calls).toEqual([[false], [false]]);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("holds both buttons and stays open while the request runs", () => {
    const { onOpenChange } = renderDialog({ pending: true });
    const cancel = screen.getByRole("button", { name: "Cancel" }) as HTMLButtonElement;
    const confirm = screen.getByRole("button", { name: "Sign out everywhere" }) as HTMLButtonElement;
    expect([cancel.disabled, confirm.disabled]).toEqual([true, true]);
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("says when the request failed", () => {
    renderDialog({ failed: true });
    expect(screen.getByRole("alert").textContent).toContain("That didn’t work. Try again.");
  });
});
