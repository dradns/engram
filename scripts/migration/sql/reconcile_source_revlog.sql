-- One row per Anki review: the card identity (GUID, ordinal) and the review's millisecond id, which
-- the importer turns into reviews.reviewed_at. reconcile.py matches the two logs on that identity.
select n.guid, c.ord, r.id, r.ease, r.ivl, r.type
  from anki_compat.revlog r
  join anki_compat.cards c on c.id = r.cid
  join anki_compat.notes n on n.id = c.nid
 order by n.guid, c.ord, r.id;
