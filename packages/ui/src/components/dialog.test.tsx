// What a static render can show: the markup, the names, the look and the buttons. Not covered here (it
// needs a browser: neither node nor jsdom has `showModal`): that `open` opens it as a modal, that Escape
// closes it and calls `onClose`, that the focus starts on `data-autofocus` and returns to the opener.
// The screen that first uses it proves those in its e2e spec, and that a busy dialog does not close on
// Escape (its `cancel` is prevented; the handler is not reachable without a DOM).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConfirmDialog, Dialog, ownEvent } from "./dialog";

const noop = () => {};
const classes = (tag: string) => /class="([^"]*)"/.exec(tag)![1]!.split(" ");

describe("Dialog", () => {
  const html = renderToStaticMarkup(
    <Dialog
      open={false}
      onClose={noop}
      title="Publish?"
      description="Customers will be answered from it."
      actions={<button type="button">OK</button>}
    >
      Body
    </Dialog>,
  );

  it("is a native dialog, closed in the markup, named by its title and described by its line", () => {
    const tag = /^<dialog [^>]*>/.exec(html)![0];
    expect(tag).not.toMatch(/\bopen\b/);
    const labelledBy = /aria-labelledby="([^"]+)"/.exec(tag)![1];
    const describedBy = /aria-describedby="([^"]+)"/.exec(tag)![1];
    expect(html).toContain(`<h2 id="${labelledBy}" class="text-h2 text-foreground">Publish?</h2>`);
    expect(html).toContain(`<p id="${describedBy}" class="mt-2 text-muted-foreground">Customers`);
    expect(html).toContain('<div class="mt-4">Body</div>');
    expect(html).toMatch(
      /<div class="mt-6 flex flex-wrap justify-end gap-2"><button type="button">OK<\/button><\/div><\/dialog>$/,
    );
  });

  it("is a white 12 px panel with the medium shadow, over the overlay scrim, in the modal layer", () => {
    expect(classes(/^<dialog [^>]*>/.exec(html)![0])).toEqual(
      expect.arrayContaining([
        "rounded-xl",
        "bg-card",
        "shadow-md",
        "backdrop:bg-overlay",
        "z-modal",
        "max-w-md",
        "m-auto",
      ]),
    );
    expect(html).not.toMatch(/outline-(none|hidden)|(^|[\s"])ring|\b(?:left|right)-|\b[mp][lr]-/);
  });

  it("with no description is not described by anything", () => {
    const bare = renderToStaticMarkup(<Dialog open={false} onClose={noop} title="T" />);
    expect(bare).not.toContain("aria-describedby");
    expect(bare).not.toMatch(/<p |mt-4|mt-6/);
  });
});

describe("ConfirmDialog", () => {
  const render = (tone?: "primary" | "destructive", loading?: boolean) =>
    renderToStaticMarkup(
      <ConfirmDialog
        open={false}
        onCancel={noop}
        onConfirm={noop}
        title="Delete?"
        confirmLabel="Delete"
        cancelLabel="Keep"
        tone={tone}
        loading={loading}
      />,
    );
  const buttons = (html: string) => [...html.matchAll(/<button [^>]*>/g)].map((m) => m[0]);

  it("has cancel then confirm, the confirm primary by default and the focus left to the platform", () => {
    const [cancel, confirm] = buttons(render());
    expect(cancel).toContain('data-variant="secondary"');
    expect(confirm).toContain('data-variant="primary"');
    expect(cancel).not.toContain("data-autofocus");
    expect(render()).toMatch(/>Keep<\/button><button [^>]*>Delete<\/button>/);
  });

  it("destructive: a red confirm, and the focus starts on cancel", () => {
    const [cancel, confirm] = buttons(render("destructive"));
    expect(confirm).toContain('data-variant="destructive"');
    expect(cancel).toContain('data-autofocus=""');
  });

  it("focusCancel starts the focus on cancel and keeps the confirm primary", () => {
    const html = renderToStaticMarkup(
      <ConfirmDialog
        open={false}
        onCancel={noop}
        onConfirm={noop}
        title="Restore?"
        confirmLabel="Restore"
        cancelLabel="Not now"
        focusCancel
      />,
    );
    const [cancel, confirm] = buttons(html);
    expect(cancel).toContain('data-autofocus=""');
    expect(confirm).toContain('data-variant="primary"');
  });

  it("while the action runs the confirm spins and neither can be pressed", () => {
    const [cancel, confirm] = buttons(render("primary", true));
    expect(confirm).toContain('aria-busy="true"');
    expect(confirm).toContain('disabled=""');
    expect(cancel).toContain('disabled=""');
  });

  it("while the action runs the dialog can hold the focus its disabled buttons lose, and not otherwise", () => {
    expect(/^<dialog [^>]*>/.exec(render("destructive", true))![0]).toContain('tabindex="-1"');
    expect(/^<dialog [^>]*>/.exec(render("destructive"))![0]).not.toContain("tabindex");
  });
});

// T321: a dialog opened from inside another (the block question inside "פרטי שיחה") closed the one under it: React hands the
// `close` of the inner dialog to the `onClose` of the outer one too. Only an event of the dialog's own element counts.
describe("a dialog inside a dialog", () => {
  const outer = {};
  const inner = {};
  it("hears its own close and cancel, and not the one of a dialog in its tree", () => {
    expect(ownEvent({ target: outer, currentTarget: outer })).toBe(true);
    expect(ownEvent({ target: inner, currentTarget: outer })).toBe(false);
  });
});
