// The line icons of the businesses list (the owner's businesses design, 2026-12): one per business
// category, a plus for the create button and the chevron of each row. Same drawing rules as the sign-in
// icons (`auth-icons.tsx`): 24-unit box, 1.75 px stroke, `currentColor`, decoration only.
import type { Category } from "../api/businesses";
import { Icon } from "./auth-icons";

type IconProps = { className?: string };

function ScissorsIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <circle cx="6" cy="18" r="2.75" />
      <circle cx="18" cy="18" r="2.75" />
      <path d="M8 16 17.5 3.5M16 16 6.5 3.5" />
    </Icon>
  );
}

function CombIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <rect x="3" y="6" width="18" height="5" rx="1.5" />
      <path d="M5.5 11v7M9 11v7M12.5 11v7M16 11v7M19.5 11v4.5" />
    </Icon>
  );
}

function NailPolishIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M10 3h4v6h-4z" />
      <rect x="6.5" y="9" width="11" height="12" rx="2.5" />
      <path d="M10 14.5h4" />
    </Icon>
  );
}

function SparklesIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M10 3.5 11.6 8.4 16.5 10 11.6 11.6 10 16.5 8.4 11.6 3.5 10 8.4 8.4Z" />
      <path d="M18 14.5 18.8 16.7 21 17.5 18.8 18.3 18 20.5 17.2 18.3 15 17.5 17.2 16.7Z" />
    </Icon>
  );
}

function StoreIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M4 9.5V20h16V9.5" />
      <path d="M3 9.5 4.5 4h15L21 9.5a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0Z" />
      <path d="M9.5 20v-5h5v5" />
    </Icon>
  );
}

// `Record<Category, ...>`: `tsc` fails when the contract gains a category with no icon here.
const CATEGORY_ICON = {
  hair_salon: CombIcon,
  barbershop: ScissorsIcon,
  nail_studio: NailPolishIcon,
  beauty_salon: SparklesIcon,
  other: StoreIcon,
} as const satisfies Record<Category, (props: IconProps) => React.ReactElement>;

export function CategoryIcon({ category, className }: { category: Category } & IconProps) {
  const Drawn = CATEGORY_ICON[category] ?? StoreIcon;
  return <Drawn className={className} />;
}

export function PlusIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M12 5v14M5 12h14" />
    </Icon>
  );
}

// Points to the end of the line: right in English, left in Hebrew (mirrored by the caller's `rtl:`).
export function ChevronEndIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="m9.5 6 6 6-6 6" />
    </Icon>
  );
}
