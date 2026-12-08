import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  AgentBubble,
  ChatAction,
  ChatComposer,
  ChatNote,
  ChatProblem,
  OwnerBubble,
} from "./chat-parts";

const html = (element: React.ReactNode) => renderToStaticMarkup(element);
const classOf = (out: string, slot: string) =>
  new RegExp(`data-chat="${slot}" class="([^"]*)"`).exec(out)![1]!.split(" ");

describe("the one chat look", () => {
  it("draws the agent's bubble on the neutral fill, on the start side, with the name above in cobalt", () => {
    const out = html(<AgentBubble name="סוכן ההקמה">שלום</AgentBubble>);
    expect(out).toContain('<span class="text-caption font-medium text-brand">סוכן ההקמה</span>');
    expect(classOf(out, "agent")).toEqual(
      expect.arrayContaining(["self-start", "max-w-11/12", "sm:max-w-4/5"]),
    );
    expect(out).toMatch(
      /class="rounded-xl px-3\.5 py-2\.5 text-sm leading-\[1\.6\] text-foreground bg-secondary">שלום</,
    );
  });

  it("lets the caller mute the agent's bubble (writing…) without another colour", () => {
    const out = html(
      <AgentBubble name="x" className="text-muted-foreground">
        …
      </AgentBubble>,
    );
    expect(out).toContain("bg-secondary text-muted-foreground");
    expect(out).not.toContain("text-foreground bg-secondary text-muted-foreground");
  });

  it("draws the owner's bubble on the soft cobalt fill with its hairline, on the end side, named for a screen reader", () => {
    const out = html(<OwnerBubble who="אתם">תספורת</OwnerBubble>);
    const classes = classOf(out, "owner");
    expect(classes).toEqual(
      expect.arrayContaining([
        "bg-accent",
        "border",
        "border-accent-border",
        "rounded-xl",
        "self-end",
        "max-w-11/12",
        "sm:max-w-4/5",
      ]),
    );
    expect(classes).not.toContain("bg-secondary");
    expect(out).toContain('<span class="sr-only">אתם: </span>תספורת');
    // No name in sight on the owner's side.
    expect(out).not.toContain("text-brand");
  });

  it("draws a line between bubbles centred and muted, and an action across the chat with its status", () => {
    expect(html(<ChatNote>דילגנו</ChatNote>)).toBe(
      '<p class="self-center text-center text-small text-muted-foreground">דילגנו</p>',
    );
    const action = html(
      <ChatAction icon={<svg />} status={<b>נרשמה</b>} details={<details />}>
        רשמה הודעה
      </ChatAction>,
    );
    expect(classOf(action, "action")).toEqual(
      expect.arrayContaining(["w-full", "text-small", "text-muted-foreground", "border"]),
    );
    expect(action).toContain('<span aria-hidden="true"');
    expect(action).toContain(
      '<span class="min-w-0 flex-1 text-foreground">רשמה הודעה</span><b>נרשמה</b>',
    );
    expect(action).toContain("<details></details>");
  });

  // T221 (ux minor g): the kit's danger Alert (its icon, its soft fill), not a box drawn here.
  it("draws a failure as the kit's danger Alert, text on its soft fill", () => {
    const out = html(
      <ChatProblem retry={{ label: "שוב", onClick: () => undefined }}>לא הצליח</ChatProblem>,
    );
    expect(out).toMatch(/^<div data-slot="alert" data-tone="danger"[^>]* data-chat="problem"/);
    expect(/^<div [^>]*class="([^"]*)"/.exec(out)![1]!.split(" ")).toEqual(
      expect.arrayContaining(["bg-destructive-soft"]),
    );
    expect(out).not.toMatch(/bg-destructive[ "]/);
    // The retry is the same small secondary button on both screens, with the kit's 44 px tap layer.
    expect(out).toContain('data-variant="secondary"');
    expect(out).toContain('data-size="sm"');
    expect(out.match(/<button/g)).toHaveLength(1);
    expect(html(<ChatProblem>לא הצליח</ChatProblem>)).not.toContain("<button");
  });

  it("has the composer's two live regions in the page while empty, a label, the hint and one primary send", () => {
    const props = {
      id: "c-text",
      hintId: "c-hint",
      label: "הודעה",
      hint: "Enter שולח",
      value: "",
      maxLength: 2000,
      inputRef: null,
      onValueChange: () => undefined,
      onSubmit: () => undefined,
      sendLabel: "שליחה",
      sendDisabled: true,
    };
    const out = html(<ChatComposer {...props} />);
    expect(out).toMatch(
      /<div role="status" class="[^"]*"><\/div><div role="alert" class="[^"]*"><\/div>/,
    );
    // T221 (ux minor g): filled, each holds the kit's Alert in its tone (info, danger); the region stays the live one.
    const filled = html(<ChatComposer {...props} status="בודק" alert="נכשל" />);
    expect(filled).toMatch(
      /<div role="status" class="[^"]*"><div data-slot="alert" data-tone="info"/,
    );
    expect(filled).toMatch(
      /<div role="alert" class="[^"]*"><div data-slot="alert" data-tone="danger"/,
    );
    // T212: a notice built from conditions that are all false says nothing, so no empty Alert; one that holds text shows.
    const nothing = html(
      <ChatComposer
        {...props}
        alert={
          <>
            {false}
            {null}
          </>
        }
      />,
    );
    expect(nothing).not.toContain('data-slot="alert"');
    const something = html(
      <ChatComposer
        {...props}
        alert={
          <>
            {false}
            <p>נכשל</p>
          </>
        }
      />,
    );
    expect(something).toMatch(
      /<div role="alert" class="[^"]*"><div data-slot="alert" data-tone="danger"/,
    );
    expect(out).toContain('<label data-slot="label"');
    expect(out).toContain('for="c-text"');
    expect(out).toContain('aria-describedby="c-hint"');
    expect(out).toContain('<p id="c-hint" class="text-small text-muted-foreground">Enter שולח</p>');
    expect(out.match(/type="submit"/g)).toHaveLength(1);
    expect(out).toContain("disabled");
    // Where there is a keyboard only (the setup screen's choice).
    expect(html(<ChatComposer {...props} hintWhere="keyboard" />)).toContain(
      "hidden sm:pointer-fine:block",
    );
  });
});
