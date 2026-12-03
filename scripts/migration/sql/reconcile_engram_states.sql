-- One row per imported Engram card state: identity, state name, due date (empty for NULL), the
-- scheduled day count and the counters the import carries over from the Anki card row.
select regexp_replace(n.external_ref, '^anki:', ''), c.ordinal, s.state,
       coalesce(to_char(s.due_at at time zone 'UTC', 'YYYY-MM-DD'), ''),
       coalesce(s.scheduled_days, 0), coalesce(s.reps, 0), coalesce(s.lapses, 0),
       case when s.suspended_at is null then 'f' else 't' end
  from card_states s
  join cards c on c.id = s.card_id
  join notes n on n.id = c.note_id
 where n.external_ref is not null
 order by 1, 2;
