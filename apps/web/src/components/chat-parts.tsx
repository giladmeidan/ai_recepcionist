import { Fragment, isValidElement } from "react";
import { Alert, Button, cn, Label, Textarea } from "@aibos/ui";

// The one chat look of the setup agent (T203) and the playground (T105), in the design system's language (T219,
// `docs/design-system.md`): the agent's or the receptionist's bubble on the neutral fill with the name above it in
// cobalt, the owner's or the customer's on the soft cobalt fill with its hairline, the lines between bubbles (what was
// done, what was skipped), a failure in the chat, the bar above the chat and the composer under it. No text of its own:
// every word comes in as a prop, and what a person or the model wrote is passed in as TEXT by the caller.

const BUBBLE = "rounded-xl px-3.5 py-2.5 text-sm leading-[1.6] text-foreground";
// The widths of the two sides: the same on both screens.
export const AGENT_SIDE = "max-w-11/12 self-start sm:max-w-4/5";
export const OWNER_SIDE = "max-w-11/12 self-end sm:max-w-4/5";

// The agent's (or the receptionist's) bubble: the name above, on the start side.
export function AgentBubble({
  name,
  children,
  className,
}: {
  name: React.ReactNode;
  children: React.ReactNode;
  // Reaches the bubble itself (the muted text of "writing…").
  className?: string;
}) {
  return (
    <div data-chat="agent" className={cn("flex flex-col gap-1", AGENT_SIDE)}>
      <span className="text-caption font-medium text-brand">{name}</span>
      <div className={cn(BUBBLE, "bg-secondary", className)}>{children}</div>
    </div>
  );
}

// The owner's (or the customer's) bubble, on the end side: who wrote it is said to a screen reader only.
export function OwnerBubble({
  who,
  children,
  className,
}: {
  who: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      data-chat="owner"
      className={cn(BUBBLE, "border border-accent-border bg-accent", OWNER_SIDE, className)}
    >
      <span className="sr-only">{who}: </span>
      {children}
    </div>
  );
}

// A short line between the bubbles about the chat itself ("skipped"): centred, muted, small.
export function ChatNote({ children }: { children: React.ReactNode }) {
  return <p className="self-center text-center text-small text-muted-foreground">{children}</p>;
}

// What was done between two bubbles (the receptionist's action): across the chat, muted and small, its words in the
// foreground colour, a status at the end and, under it, what is folded (the technical details).
export function ChatAction({
  icon,
  status,
  children,
  details,
}: {
  // Decorative.
  icon?: React.ReactNode;
  status?: React.ReactNode;
  children: React.ReactNode;
  details?: React.ReactNode;
}) {
  return (
    <div
      data-chat="action"
      className="flex w-full flex-col gap-1 rounded-lg border bg-background px-3 py-2 text-small text-muted-foreground"
    >
      <div className="flex items-start gap-2">
        {icon != null && (
          <span aria-hidden="true" className="mt-0.75 shrink-0 [&_svg]:size-3.5">
            {icon}
          </span>
        )}
        <span className="min-w-0 flex-1 text-foreground">{children}</span>
        {status}
      </div>
      {details}
    </div>
  );
}

// A turn that failed: what to do, as the kit's danger Alert (T221), and the button that tries again (the same on both screens:
// small to see, with the kit's 44 px tap layer). No retry: the turn is not the last, or something else is running.
export function ChatProblem({
  children,
  retry = null,
}: {
  children: React.ReactNode;
  retry?: { label: string; onClick: () => void } | null;
}) {
  return (
    <Alert
      tone="danger"
      data-chat="problem"
      actions={
        retry === null ? undefined : (
          <Button type="button" variant="secondary" size="sm" onClick={retry.onClick}>
            {retry.label}
          </Button>
        )
      }
    >
      {children}
    </Alert>
  );
}

// A speech bubble, for a chat's empty states (decorative: the caller's tile hides it from a screen reader).
export function ChatIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M5.5 4h13A1.5 1.5 0 0 1 20 5.5v9a1.5 1.5 0 0 1-1.5 1.5H10l-4.5 4v-4A1.5 1.5 0 0 1 4 14.5v-9A1.5 1.5 0 0 1 5.5 4z" />
    </svg>
  );
}

// The bar at the top of the chat: a cobalt dot and who, or which version, the chat is with.
export function ChatBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2.5 border-b px-4.5 py-3.5">
      <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-brand" />
      {children}
    </div>
  );
}

// The regions above the composer: the calm one for what repairs itself, the red one for what needs the person. Both
// are in the page from the start and empty until there is something to say, so what comes is announced; then each
// holds the kit's Alert in its tone (T221).
const REGION = "not-empty:mb-2";
// A fragment of nothing (`<>{false}{false}</>`) says nothing: a caller that builds its notice from conditions gets no
// empty Alert (T212).
const said = (value: React.ReactNode): boolean => {
  if (Array.isArray(value)) return value.some(said);
  if (isValidElement<{ children?: React.ReactNode }>(value) && value.type === Fragment) {
    return said(value.props.children);
  }
  return value != null && value !== false && value !== true && value !== "";
};

// The message box and the one primary button that sends it, at the bottom of the chat's card (sticky to the window's
// bottom). Enter sends, Shift+Enter is a new line, and nothing is sent while a word is being composed (an IME).
export function ChatComposer({
  id,
  hintId,
  describedBy,
  label,
  hint,
  // "keyboard": the hint is said only where there is a keyboard, not on a phone or a touch screen.
  hintWhere = "always",
  placeholder,
  value,
  maxLength,
  inputRef,
  onValueChange,
  onSubmit,
  sendLabel,
  sendDisabled,
  status,
  alert,
  secondary,
  compact = false,
}: {
  id: string;
  hintId: string;
  // The id of other words on the page that describe the field too, said before the hint.
  describedBy?: string;
  label: string;
  hint: string;
  hintWhere?: "always" | "keyboard";
  placeholder?: string;
  value: string;
  maxLength: number;
  inputRef: React.Ref<HTMLTextAreaElement>;
  onValueChange: (text: string) => void;
  onSubmit: () => void;
  sendLabel: string;
  sendDisabled: boolean;
  status?: React.ReactNode;
  alert?: React.ReactNode;
  // A quiet button beside the send button (the setup's "לא עכשיו", T224); stacked under it on a phone.
  secondary?: React.ReactNode;
  // The two buttons stay in one row on a phone, so the composer is one line tall: the setup's answer panel (T225) is drawn
  // above it and the composer must not cover half of it.
  compact?: boolean;
}) {
  const send = (
    <Button type="submit" disabled={sendDisabled}>
      {sendLabel}
    </Button>
  );
  return (
    <div className="sticky bottom-0 rounded-b-xl border-t bg-card p-3">
      <div role="status" className={REGION}>
        {said(status) && <Alert tone="info">{status}</Alert>}
      </div>
      <div role="alert" className={REGION}>
        {said(alert) && <Alert tone="danger">{alert}</Alert>}
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
        className="flex flex-col gap-1.5"
      >
        <Label htmlFor={id} className="sr-only">
          {label}
        </Label>
        <div className="flex items-end gap-2">
          <Textarea
            ref={inputRef}
            id={id}
            rows={1}
            maxLength={maxLength}
            value={value}
            placeholder={placeholder}
            aria-describedby={describedBy ? `${describedBy} ${hintId}` : hintId}
            className="max-h-40 min-h-11 resize-none"
            dir="auto"
            onChange={(event) => onValueChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                onSubmit();
              }
            }}
          />
          {secondary ? (
            <div
              className={cn(
                "flex gap-1 sm:flex-row sm:items-center sm:gap-2",
                compact ? "flex-row items-center gap-2" : "flex-col items-stretch",
              )}
            >
              {send}
              {secondary}
            </div>
          ) : (
            send
          )}
        </div>
        <p
          id={hintId}
          className={cn(
            "text-small text-muted-foreground",
            hintWhere === "keyboard" && "hidden sm:pointer-fine:block",
          )}
        >
          {hint}
        </p>
      </form>
    </div>
  );
}
