"use client";

// A modal dialog on the platform's `<dialog>`: `showModal()` puts it in the top layer, makes the page
// behind it inert, keeps the focus inside, and closes it on Escape. Controlled by `open`; `onClose` runs
// when it closes by Escape (or any way other than `open` turning false). On close the focus goes back
// to what had it before it opened (browsers do this; this does it too, for those that do not).
//
// Look: a white panel, 12 px radius, the medium shadow, 24 px padding, at most 448 px wide and 16 px
// from each edge of a phone; the page behind is dimmed by the `--overlay` scrim. The top layer is above
// every z-index; `z-modal` only names the layer. A title (`h2`, and the dialog's name), an optional
// description (its description), a body and the actions at the end. The element marked
// `data-autofocus` gets the focus when it opens (else the platform's choice: the first control).
//
// `busy`: something the dialog started is running, so it cannot be dismissed. Escape's `cancel` is
// prevented, and if the browser closes it anyway (Chrome lets a second Escape through when no press came
// between) it opens again at once and the owner is not told. If the focus was on a control that is now
// disabled (the pressed button), it moves to the dialog itself (`tabIndex=-1` while busy), not out of it.
//
// `ConfirmDialog` asks before an action: a cancel and a confirm button, the confirm `primary` or
// `destructive`. For a destructive one the focus starts on cancel. No text of its own: every label
// comes as a prop. While `loading` it is `busy`.
import * as React from "react";
import { cn } from "../lib/utils";
import { Button } from "./button";

// React passes a `close` or `cancel` of a dialog on to the `onClose`/`onCancel` of every dialog around it in the React tree
// (they do not bubble in the page, but React's synthetic events do). A dialog opened from inside another one (a question
// asked from "פרטי שיחה") would otherwise close the one it was opened from when it closes. Only its own events count.
function ownEvent(event: { target: unknown; currentTarget: unknown }): boolean {
  return event.target === event.currentTarget;
}

function Dialog({
  open,
  onClose,
  title,
  description,
  actions,
  busy = false,
  onCancel,
  className,
  children,
  ...props
}: Omit<React.ComponentProps<"dialog">, "open" | "title" | "onClose"> & {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  busy?: boolean;
}) {
  const dialog = React.useRef<HTMLDialogElement>(null);
  const opener = React.useRef<Element | null>(null);
  const wanted = React.useRef(open);
  const held = React.useRef(busy);
  const id = React.useId();
  const titleId = `${id}-title`;
  const descriptionId = `${id}-description`;

  React.useEffect(() => {
    wanted.current = open;
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) {
      opener.current = document.activeElement;
      element.showModal();
      element.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    } else if (!open && element.open) {
      element.close();
    }
  }, [open]);

  React.useEffect(() => {
    held.current = busy;
    const element = dialog.current;
    if (!busy || !element?.open) return;
    const active = document.activeElement;
    if (
      !(active instanceof HTMLElement) ||
      !element.contains(active) ||
      active.matches(":disabled")
    ) {
      element.focus();
    }
  }, [busy]);

  function cancelled(event: React.SyntheticEvent<HTMLDialogElement>) {
    if (!ownEvent(event)) return;
    if (held.current) event.preventDefault();
    onCancel?.(event);
  }

  function closed(event: React.SyntheticEvent<HTMLDialogElement>) {
    if (!ownEvent(event)) return;
    const element = dialog.current;
    // The browser sends `close` a moment later. Opened again in between: it is the last closing's event, not this one's.
    if (element?.open) return;
    // Closed by the browser while busy, and still wanted open: open it again, the focus on the dialog.
    if (held.current && wanted.current && element) {
      element.showModal();
      element.focus();
      return;
    }
    const back = opener.current;
    opener.current = null;
    if (back instanceof HTMLElement && back.isConnected) back.focus();
    // Closed by Escape: tell the owner of `open`. Closed because `open` turned false: it knows.
    if (wanted.current) onClose();
  }

  return (
    <dialog
      ref={dialog}
      data-slot="dialog"
      aria-labelledby={titleId}
      aria-describedby={description != null ? descriptionId : undefined}
      // Focusable by script only, so the focus has somewhere to stay while the controls are disabled.
      tabIndex={busy ? -1 : undefined}
      onCancel={cancelled}
      onClose={closed}
      className={cn(
        "z-modal m-auto w-[calc(100%-2rem)] max-w-md rounded-xl border border-border bg-card p-6 text-card-foreground shadow-md backdrop:bg-overlay",
        className,
      )}
      {...props}
    >
      <h2 id={titleId} className="text-h2 text-foreground">
        {title}
      </h2>
      {description != null && (
        <p id={descriptionId} className="mt-2 text-muted-foreground">
          {description}
        </p>
      )}
      {children != null && <div className="mt-4">{children}</div>}
      {actions != null && <div className="mt-6 flex flex-wrap justify-end gap-2">{actions}</div>}
    </dialog>
  );
}

function ConfirmDialog({
  open,
  onCancel,
  onConfirm,
  title,
  description,
  confirmLabel,
  cancelLabel,
  tone = "primary",
  focusCancel = false,
  loading = false,
  children,
}: {
  open: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  confirmLabel: React.ReactNode;
  cancelLabel: React.ReactNode;
  tone?: "primary" | "destructive";
  // The focus starts on cancel without the destructive colours (an action that is safe to undo but costs a step).
  focusCancel?: boolean;
  // The confirmed action runs: the confirm button spins and cannot be pressed twice.
  loading?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title={title}
      description={description}
      busy={loading}
      actions={
        <>
          <Button
            type="button"
            variant="secondary"
            onClick={onCancel}
            disabled={loading}
            data-autofocus={tone === "destructive" || focusCancel ? "" : undefined}
          >
            {cancelLabel}
          </Button>
          <Button type="button" variant={tone} onClick={onConfirm} loading={loading}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      {children}
    </Dialog>
  );
}

export { ConfirmDialog, Dialog, ownEvent };
