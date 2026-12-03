-- One row per Anki card's scheduling state: the identity plus the fields the importer maps.
-- type is Anki's 0 new / 1 learning / 2 review / 3 relearning; queue -1 marks a suspended card;
-- a review card's due is days since the collection creation timestamp.
select n.guid, c.ord, c.type, c.queue, c.due, c.ivl, c.reps, c.lapses
  from anki_compat.cards c
  join anki_compat.notes n on n.id = c.nid
 order by n.guid, c.ord;
