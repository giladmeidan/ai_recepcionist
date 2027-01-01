-- T373 (ADR-046): a small gift for a regular customer. Four columns: no table, policy, role or
-- function; no row is written, and no grant that was there changes.
--
-- 1. The rule, beside the other booking rules, with the same owner, readers and writers:
--    `gift_visits` (3 to 10), `gift_text` (the owner's words, one line of at most 60 characters)
--    and `gift_from`, the first local day that counts. A null `gift_from` is "off"; the number and
--    the words stay for next time, and a day is set only with both.
--    A member may write both dates past our code, so both are held to 2020 to 2100: a year the
--    code cannot read would break the reads.
-- 2. `diary_appointments.gift_given_at`: when the desk pressed "given". Nothing is counted or
--    stored beside it: code works the count out on every read (`modules/diary/gift.py`).
-- 3. WHO WRITES. Members get UPDATE on the four columns, by name; the policies there already say
--    who (the rule: an owner or an administrator; an appointment: the desk). A member's INSERT of
--    an appointment names its columns (T353), so no new row comes with a mark.
-- 4. THE WORKER SETS NOTHING: its job role's INSERT and UPDATE name their columns, and none of
--    these is among them. It can read them, as it reads the two tables; nothing it runs asks.
--
-- Taken back, if ever, by a later migration that drops the four columns. Nothing here is
-- cluster-wide. Nothing is granted to `anon`, `service_role`, `public` or `aibos_job`.

alter table public.diary_settings
  add column gift_visits integer
    constraint diary_settings_gift_visits_check check (gift_visits between 3 and 10),
  -- One line: no control character and no line or paragraph separator.
  add column gift_text text
    constraint diary_settings_gift_text_check check (
      char_length(gift_text) between 1 and 60
      and gift_text !~ '[\x01-\x1F\x7F-\x9F\u2028\u2029]'),
  add column gift_from date
    constraint diary_settings_gift_from_range_check check (
      gift_from between date '2020-01-01' and date '2100-12-31'),
  add constraint diary_settings_gift_on_check check (
    gift_from is null or (gift_visits is not null and gift_text is not null));

alter table public.diary_appointments
  add column gift_given_at timestamptz
    constraint diary_appointments_gift_given_at_check check (
      gift_given_at >= timestamptz '2020-01-01 00:00:00+00'
      and gift_given_at < timestamptz '2101-01-01 00:00:00+00');

grant update (gift_visits, gift_text, gift_from) on public.diary_settings to authenticated;
grant update (gift_given_at) on public.diary_appointments to authenticated;

comment on column public.diary_settings.gift_from is
  'The first local day that counts toward the gift (T373); null while the gift is off.';
comment on column public.diary_settings.gift_text is
  'The gift in the owner''s own words (T373). Owner text: never logged or copied elsewhere.';
comment on column public.diary_appointments.gift_given_at is
  'When the desk said the gift was given (T373); it counts only while the appointment is booked.';
