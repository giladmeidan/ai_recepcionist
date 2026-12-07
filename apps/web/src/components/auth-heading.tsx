// The top of an auth card (T214): the page title and one line saying what the page does. The title
// keeps the design's page-title size (24 px, weight 500); the line is the secondary text.
export function AuthHeading({ title, description }: { title: string; description?: string }) {
  return (
    <>
      <h1 className="text-2xl font-medium">{title}</h1>
      {description ? <p className="mt-2 text-small text-muted-foreground">{description}</p> : null}
    </>
  );
}
