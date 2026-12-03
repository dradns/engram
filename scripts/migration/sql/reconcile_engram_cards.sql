-- One row per imported Engram card: note GUID (without the anki: prefix), ordinal, the flattened
-- deck path (empty for the top deck) and the Engram deck name.
select regexp_replace(n.external_ref, '^anki:', ''), c.ordinal, coalesce(c.deck_path, ''), d.name
  from cards c
  join notes n on n.id = c.note_id
  join decks d on d.id = n.deck_id
 where n.external_ref is not null
 order by 1, 2;
