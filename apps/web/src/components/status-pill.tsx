import { Badge } from "@aibos/ui";

// The screens' status pill, by the names they use for its tones: a thin wrapper over the kit's `Badge`
// (docs/design-system.md, "Badge / StatusPill"). An approved state is the kit's success, the cobalt pair with a check
// mark, so it is not told from a cobalt `brand` badge by colour alone (ADR-029: no green).
const TONES = {
  approved: "success",
  neutral: "neutral",
  warning: "warning",
  danger: "danger",
} as const;

export function StatusPill({
  tone,
  children,
}: {
  tone: keyof typeof TONES;
  children: React.ReactNode;
}) {
  return (
    <Badge tone={TONES[tone]} check={tone === "approved"}>
      {children}
    </Badge>
  );
}
