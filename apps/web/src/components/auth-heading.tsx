import { BrandMark } from "@aibos/ui";

// The top of the sign-in frame's panel (T214, T217 after the owner's mockup): the brand mark, the
// page's title (the page's one `h1`) and one line saying what the page does, centred. The mark is
// decorative (`BrandMark` is `aria-hidden`) and never mirrored.
export function AuthHeading({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex flex-col items-center text-center">
      <BrandMark size={40} />
      <h1 className="mt-4 text-h1">{title}</h1>
      {description ? <p className="mt-2 text-small text-muted-foreground">{description}</p> : null}
    </div>
  );
}
