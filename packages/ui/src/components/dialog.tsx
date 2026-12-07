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
// `ConfirmDialog` asks before an action: a cancel and a confirm button, the confirm `primary` or
// `destructive`. For a destructive one the focus starts on cancel. No text of its own: every label
// comes as a prop.
import * as React from "react";
import { cn } from "../lib/utils";
import { Button } from "./button";

function Dialog({
  open,
  onClose,
  title,
  description,
  actions,
  className,
  children,
  ...props
}: Omit<React.ComponentProps<"dialog">, "open" | "title" | "onClose"> & {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  const dialog = React.useRef<HTMLDialogElement>(null);
  const opener = React.useRef<Element | null>(null);
  const wanted = React.useRef(open);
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

  function closed() {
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
      actions={
        <>
          <Button
            type="button"
            variant="secondary"
            onClick={onCancel}
            disabled={loading}
            data-autofocus={tone === "destructive" ? "" : undefined}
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

export { ConfirmDialog, Dialog };
