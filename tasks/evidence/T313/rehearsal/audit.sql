-- T313 criterion 10: every action row of the rehearsal's business has its own audit_events row
-- (same business, matched by target_id = the row's id, with the action's own code).
\set b '''28085eef-653b-45c7-96cc-514664ad404f'''
with rows as (
  select 'bookings' t, b.id, b.business_id, 'booking.created' act, c.simulated from bookings b join conversations c on c.id = b.conversation_id
  union all select 'leads', l.id, l.business_id, 'lead.captured', c.simulated from leads l join conversations c on c.id = l.conversation_id
  union all select 'messages_taken', m.id, m.business_id, 'message.taken', c.simulated from messages_taken m join conversations c on c.id = m.conversation_id
  union all select 'handoffs', h.id, h.business_id, 'handoff.requested', c.simulated from handoffs h join conversations c on c.id = h.conversation_id
  union all select 'staff_replies', s.id, s.business_id, 'staff_reply.created', c.simulated from staff_replies s join conversations c on c.id = s.conversation_id
)
select k.t as table, sm.s as simulated, count(r.id) as rows,
       count(r.id) filter (where (select count(*) from audit_events a where a.business_id = r.business_id and a.target_id = r.id and a.action = r.act) = 1) as with_one_audit_row,
       count(r.id) filter (where not exists (select 1 from audit_events a where a.business_id = r.business_id and a.target_id = r.id and a.action = r.act)) as without
from (values ('bookings'), ('leads'), ('messages_taken'), ('handoffs'), ('staff_replies')) k(t)
cross join (values (false), (true)) sm(s)
left join rows r on r.t = k.t and r.simulated = sm.s and r.business_id = :b
group by 1, 2 order by 2, 1;
select action, count(*) from audit_events where business_id = :b group by 1 order by 1;
