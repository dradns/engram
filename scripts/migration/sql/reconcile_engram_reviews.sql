-- One row per Engram review of an imported card: GUID, ordinal, reviewed_at in epoch milliseconds,
-- rating and the derived pre-rating state.
select regexp_replace(n.external_ref, '^anki:', ''), c.ordinal,
       (extract(epoch from r.reviewed_at) * 1000)::bigint, r.rating, r.state_before
  from reviews r
  join cards c on c.id = r.card_id
  join notes n on n.id = c.note_id
 where n.external_ref is not null
 order by 1, 2, 3;
