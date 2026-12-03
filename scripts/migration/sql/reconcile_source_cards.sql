-- One row per Anki card: the note GUID, the card ordinal and the deck the card sits in.
-- reconcile.py joins this with the Engram side on (guid, ordinal) and derives the deck mapping.
select n.guid, c.ord, d.name
  from anki_compat.cards c
  join anki_compat.notes n on n.id = c.nid
  join anki_compat.decks d on d.id = c.did
 order by n.guid, c.ord;
