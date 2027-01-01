-- T380: five indexes, so that "שיחות", its waiting badge and "סקירה" read what they show and not
-- a business's whole history (`channels/inbox_reads.py`, `channels/overview_reads.py`). Nothing
-- else: no table, column, policy, grant or function changes, and no row is written or deleted.
--
-- Each starts with `business_id`, so a read stays inside one business. The partial ones say
-- in their condition exactly what the reads' SQL says; a read that says it in other words does not
-- use the index.
--
-- Building one stops writes to its table until it is ready (no CONCURRENTLY: migrations run in a
-- transaction, and a test forbids it). About a second in all with 320,000 messages.

-- 1. The messages a turn answers, by when they arrived: the list walks it from the newest, and
--    "סקירה" counts the customers of a week in it.
create index channel_messages_answerable_idx
  on public.channel_messages (business_id, received_at, contact_id)
  where direction = 'inbound' and handled_as in ('turn', 'fixed_reply');

-- 2. What happened in a business's chats, by time: only a chat with something in the last day can
--    be paused, so who waits is found from the last day alone.
create index conversation_events_recent_idx
  on public.conversation_events (business_id, created_at, conversation_id);

-- 3. The replies that said she does not know the answer: few, counted over all time by the list
--    and by week by "סקירה".
create index conversation_events_unknown_idx
  on public.conversation_events (business_id, created_at, conversation_id)
  where kind = 'reply' and payload ->> 'outcome' = 'unknown';

-- 4. The tool calls the code refused, by chat. The list and a chat count them, and no index held
--    them: each count read the tool calls of every business.
create index tool_invocations_refused_idx
  on public.tool_invocations (business_id, conversation_id)
  where status = 'refused';

-- 5. The customers' chats by when they started: the first chat ever, and the chats of the last day.
create index conversations_started_idx
  on public.conversations (business_id, created_at)
  where contact_id is not null;
