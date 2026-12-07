// The top of an auth card (T214; the owner's sign-in design, 2026-12): the page title, centred and
// large, and one line under it saying what the page does, in the secondary text colour.
export function AuthHeading({ title, description }: { title: string; description?: string }) {
  return (
    <div className="text-center">
      <h1 className="text-2xl leading-tight font-medium sm:text-3xl">{title}</h1>
      {description ? <p className="mt-1.5 text-sm text-muted-foreground">{description}</p> : null}
    </div>
  );
}
