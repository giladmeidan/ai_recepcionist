# Alerts: being told when the receptionist stops (T381, ADR-050)

## How you hear about it

1. **A log line**, always, at level `ERROR`, with one of three fixed names: `alert_started`, `alert_reminder`,
   `alert_ended`. Its fields: `alert` (the kind below), `count`, `since`, and for `connection_refused` also
   `business_id` and `connection_id`. Any log service can be told to watch for these names. A mail that could not be
   sent is `alert mail failed` (`WARNING`); a look that failed is `the watch tick failed`. `worker started` says
   `alert_mail: on` or `off`.
2. **A mail**, where `ALERT_SMTP_HOST` is set: kind, state, since when, count, and the section here to read. No name,
   phone, message, id or key.
3. **`GET /health/service`** on the API, for a monitor outside the system (below).

One fault is **one** alert, however many customers it touches: a mail when it starts, a reminder every 6 hours while it
lasts, and one when it ends. Every serving worker process looks once a minute; two of them never send the same one. A
mail the server did not take is tried again each minute for a day. After a stop of everything, or a deploy, a lane has
2 minutes to come up before the other calls it silent. Nothing is raised by a quiet system, a business with no published
version, a blocked customer, one the per-customer limit makes wait, a chat that waits for a person, or a message older
than WhatsApp's 24 hours.

## The alerts

### customers_lane_silent

No worker of the `customers` lane has written its sign of life for 2 minutes: **customers get no answers.** Start it
again (`job-queue.md` section 4a) and read its last log lines for why it ended. Their messages are kept and answered when
it is back. Ends when it writes again. `count` is 1.

### background_lane_silent

The same for the `background` lane: readings of files and websites, simulations, billing and the calendar clean-up wait.
Customers are still answered. Start it again.

### message_unanswered

`count` messages have waited over 5 minutes with no answer (messages being tried again during an outage are among them).
The watch gives each such customer's job again, at most 3 times. Read the other alerts first (a silent lane, a failing
model, a failed job explain it); with none, look at the jobs (`job-queue.md`) and the worker's log. Ends when none is
left: answered, handed to a person, or older than 24 hours (then WhatsApp no longer lets us answer, so an end is not
always good news; look in "שיחות"). Not seen here: a turn that hangs and never ends.

### model_failing

At least 3 model calls failed and half of all calls in 10 minutes, or the key was refused once. Check the provider's
status page, the account's credit and `ANTHROPIC_API_KEY` of the server. Which failure:
`select outcome, count(*) from public.llm_calls where created_at > now() - interval '1 hour' group by 1;` (as
`postgres`). Ends when a call is answered after the last failure, or nothing failed for an hour.

### spend_cap_reached

Model calls of all businesses reached `LLM_PLATFORM_DAILY_CAP_USD` in the last 24 hours, so new turns are refused.
Find out why the spend rose before raising it. To raise it: change the value for the API and both workers and restart
them; or wait, the window rolls. Ends when the sum is under 90% of the cap.

### connection_refused

Meta refused a business's WhatsApp connection (the token ran out or was withdrawn, or the number is gone): she cannot
send for that business. The log line has `business_id` and `connection_id`. That business's owner connects the number
again on "חיבורים" (`whatsapp-phone.md`). Ends when "בדיקת חיבור" passes or the connection is removed.

### job_failed

A job used up its attempts in the last hour. Which, as `postgres`:
`select j.id, j.task_name, j.attempts, e.at from procrastinate.procrastinate_jobs j join
procrastinate.procrastinate_events e on e.job_id = j.id and e.type = 'failed' where j.status = 'failed' order by e.at
desc limit 20;` then the worker's log lines of `task[id]`. **It ends by itself after an hour with no new failure**: the
end says no more failed, not that the work was done.

## The mail server

In the server's `.env`: `ALERT_SMTP_HOST`, `ALERT_SMTP_PORT`, `ALERT_SMTP_TLS` (`starttls`, port 587; `tls`, port 465;
`none` only for a server on the same machine), `ALERT_SMTP_USER`, `ALERT_SMTP_PASSWORD`, `ALERT_MAIL_FROM`,
`ALERT_MAIL_TO`. TLS is never skipped: a server that does not offer STARTTLS gets no mail and no password. Restart both
workers. A real mail account is the owner's to make; none is needed for local work. The limits (`WATCH_*`) are listed
with their ranges in `.env.example`.

## Try it on the laptop

1. Copy the `ALERT_*` lines of `.env.example` into `.env` (an `.env` made before T381 does not have them).
2. `make up`. A stack that was already running opens the mail port (54325) only after its next restart. Like the other
   local ports it may be reachable from your network: it is a test mailbox, nothing leaves it.
3. Run only the customers' lane: `uv run --locked --all-packages python -m aibos_workers --lane customers`.
4. After about 2 minutes: `alert_started` for `background_lane_silent` in its log, and the mail at
   `http://127.0.0.1:54324`. Start the other lane (`--lane background`): within a minute, the end.

## What an outside monitor must still cover

The watch runs inside the worker processes: **if they are all down, or the machine is, nobody inside says so.** Point a
monitor outside (any uptime service; none is set up yet, the owner's to choose) at `GET /health/service` on the API:

- Set `HEALTH_SERVICE_KEY` (`openssl rand -hex 32`) for the API and give the monitor the header `X-Health-Key`. Without
  the key the address answers 404, as if it were not there. The WhatsApp listener never serves it.
- `200 {"status":"ok"}`, or `503` whose `details[].type` names what is not ok: `customers_lane_silent`,
  `background_lane_silent`, `message_unanswered`, `model_failing`, `spend_cap_reached`, `job_failed`, `database`. The
  two lanes are read from their last sign of life, so this is right even when every worker is dead. A refused
  connection is one business's own and does not turn it red.
- Alert on anything but 200, no answer included: that covers the API, the database and the machine being down.

Neither covers: Meta or Google being down when no call says so, the web app, the quality of answers, the mail account
itself (watch `alert mail failed`).
