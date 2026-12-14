import { useTranslations } from "next-intl";
import { Badge } from "@aibos/ui";
import type { ScenarioDetail } from "../api/simulation";
import type { TurnView } from "../chat/sse";
import { ChatBar } from "./chat-parts";
import { ActionLine, Bubble, FactsUsed, FailureNotice, Said } from "./playground-parts";

// The chat of one scenario, read only: the playground's bubbles and action lines (`playground-parts.tsx`), with what she
// offered shown as it was offered and nothing to press. A text run draws her reply and her ready answers; a WhatsApp run
// draws what WhatsApp carried, from the API's rendered messages (`ScenarioDetail.whatsapp`): her text, the buttons, or
// the list with its rows, as sent. Everything the customer or the model wrote is text, never markup.
type Transcript = NonNullable<ScenarioDetail["transcript"]>;
type Whatsapp = NonNullable<ScenarioDetail["whatsapp"]>[number];

function Offered({ labels }: { labels: string[] }) {
  const t = useTranslations("Simulation.chat");
  return (
    <ul
      aria-label={t("offered")}
      className="flex list-none flex-wrap gap-2 self-start p-0 text-small"
    >
      {labels.map((label, index) => (
        <li key={index} dir="auto" className="rounded-lg border bg-card px-3 py-1.5 wrap-anywhere">
          {label}
        </li>
      ))}
    </ul>
  );
}

// One message as WhatsApp carried it: the body in her bubble, then its buttons (up to three) or a list (the button that
// opens it, then its rows).
function WhatsappBlock({ message }: { message: Whatsapp }) {
  const t = useTranslations("Simulation.whatsapp");
  return (
    <>
      <Bubble who="receptionist">
        <Said text={message.body} />
      </Bubble>
      {message.kind === "buttons" && (
        <ul
          aria-label={t("buttons")}
          data-whatsapp="buttons"
          className="flex list-none flex-wrap gap-2 self-start p-0 text-small"
        >
          {message.choices.map((choice) => (
            <li
              key={choice.id}
              dir="auto"
              className="rounded-lg border bg-card px-3 py-1.5 font-medium text-primary wrap-anywhere"
            >
              {choice.title}
            </li>
          ))}
        </ul>
      )}
      {message.kind === "list" && (
        <div
          data-whatsapp="list"
          className="flex max-w-full flex-col gap-1.5 self-start text-small"
        >
          <span dir="auto" className="font-medium text-primary">
            {message.button_text ?? t("list")}
          </span>
          <ul aria-label={t("list")} className="flex list-none flex-col gap-1 p-0">
            {message.choices.map((choice) => (
              <li
                key={choice.id}
                aria-label={t("row")}
                dir="auto"
                className="rounded-lg border bg-card px-3 py-1.5 wrap-anywhere"
              >
                {choice.title}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function ReadTurn({ turn, whatsapp }: { turn: TurnView; whatsapp: Whatsapp[] | null }) {
  const t = useTranslations("Playground");
  const parts = turn.reply?.parts ?? [];
  const texts = parts.flatMap((part) => (part.type === "text" ? [part.text] : []));
  const options = parts.flatMap((part) =>
    part.type === "choices" ? part.options.map((option) => option.label) : [],
  );
  const sent = (whatsapp ?? []).filter((message) => message.turn === turn.turn);
  return (
    <li className="flex flex-col gap-2">
      <Bubble who="customer">
        <Said text={turn.customer_text} />
      </Bubble>
      {(turn.actions ?? []).map((action, index) => (
        <ActionLine key={index} action={action} />
      ))}
      {turn.state === "replied" && whatsapp !== null && (
        <>
          {sent.map((message, index) => (
            <WhatsappBlock key={index} message={message} />
          ))}
          {turn.reply?.outcome === "unknown" && (
            <Badge tone="warning" className="self-start">
              {t("outcomeUnknown")}
            </Badge>
          )}
          <FactsUsed turn={turn} />
        </>
      )}
      {turn.state === "replied" && whatsapp === null && (
        <>
          <Bubble who="receptionist">
            {texts.map((text, index) => (
              <Said key={index} text={text} className={index > 0 ? "mt-2" : undefined} />
            ))}
          </Bubble>
          {turn.reply?.outcome === "unknown" && (
            <Badge tone="warning" className="self-start">
              {t("outcomeUnknown")}
            </Badge>
          )}
          <FactsUsed turn={turn} />
          {options.length > 0 && <Offered labels={options} />}
        </>
      )}
      {turn.state === "failed" && <FailureNotice code={turn.failure_code} onTryAgain={null} />}
      {turn.state === "running" && (
        <Bubble who="receptionist" className="text-muted-foreground">
          {t("waiting")}
        </Bubble>
      )}
    </li>
  );
}

export function SimulationTranscript({
  transcript,
  whatsapp,
  versionLabel,
}: {
  transcript: Transcript;
  // Null for a text run.
  whatsapp: ScenarioDetail["whatsapp"];
  // "טיוטה" or "גרסה N": what the chat ran on.
  versionLabel: string;
}) {
  const t = useTranslations("Simulation.detail");
  return (
    <section aria-label={t("transcript")} className="flex flex-col">
      <ChatBar>
        <p className="text-sm font-medium text-foreground">{versionLabel}</p>
      </ChatBar>
      <ol className="flex list-none flex-col gap-3.5 p-4.5">
        {whatsapp === null && (
          <li className="flex flex-col gap-2">
            <Bubble who="receptionist">
              <Said text={transcript.greeting} />
            </Bubble>
          </li>
        )}
        {transcript.turns.map((turn) => (
          <ReadTurn key={turn.turn} turn={turn} whatsapp={whatsapp ?? null} />
        ))}
      </ol>
    </section>
  );
}
