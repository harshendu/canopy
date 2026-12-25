import { useEffect, useRef, type RefObject } from "react";

/** Where Tab goes in a dialog of `count` focusable things with the focus on the `at`th (-1: outside
 *  it): the one to focus, or null to leave it to the browser. */
export function wrapFocus(count: number, at: number, back: boolean): number | null {
  if (count === 0) return null;
  if (at < 0) return back ? count - 1 : 0;
  if (back) return at === 0 ? count - 1 : null;
  return at === count - 1 ? 0 : null;
}

const FOCUSABLE =
  "button:not([disabled]), select:not([disabled]), input:not([disabled]), textarea:not([disabled]), " +
  'a[href], [tabindex="0"]';

/**
 * Keeps the keyboard in a modal dialog: the focus starts on `start` (else on the dialog, which
 * needs `tabIndex={-1}`), Tab stays inside, Escape closes, and closing hands the focus back to
 * `returnTo`, else to what had it. Pass `returnTo` when what opened the dialog is gone by then.
 */
export function useDialogFocus(
  dialog: RefObject<HTMLElement | null>,
  onClose: () => void,
  { start, returnTo }: { start?: RefObject<HTMLElement | null>; returnTo?: RefObject<HTMLElement | null> } = {},
) {
  const back = useRef(returnTo);
  const first = useRef(start ?? dialog);
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const target = back.current;
    first.current.current?.focus();
    return () => (target?.current ?? opener)?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !dialog.current) return;
      const items = [...dialog.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
      const to = wrapFocus(items.length, items.indexOf(document.activeElement as HTMLElement), e.shiftKey);
      if (to === null) return;
      e.preventDefault();
      items[to].focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dialog, onClose]);
}
