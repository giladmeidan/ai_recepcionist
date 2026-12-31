import { useTranslations } from "next-intl";
import { Button, cn } from "@aibos/ui";
import { billingCardPath } from "../business/sections";
import { Link } from "../i18n/navigation";
import { PencilIcon } from "./billing-icons";

// "הוספת כרטיס" or "החלפת כרטיס" (T460), where a card can be added here: on the card's own tile and in the notices
// about a missing or failed one.
export type CardAction = "add" | "replace";

export function CardButton({
  action,
  businessId,
  tone = "card",
}: {
  action: CardAction;
  businessId: string;
  tone?: "card" | "banner";
}) {
  const t = useTranslations("Billing.money.card");
  return (
    <Button
      asChild
      size="sm"
      variant="secondary"
      className={cn(
        "w-fit",
        tone === "banner" &&
          "border-primary-foreground/40 bg-primary-foreground text-primary hover:bg-primary-foreground/90",
      )}
    >
      <Link href={billingCardPath(businessId)} data-card-action={action}>
        <PencilIcon />
        {t(action)}
      </Link>
    </Button>
  );
}
