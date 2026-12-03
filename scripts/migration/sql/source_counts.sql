-- Source-side facts of the Anki snapshot (schema anki_compat), as one JSON object.
-- Used by 05_verify.sh; the values are what the M2 parity report compares.

select jsonb_pretty(jsonb_build_object(
  'notes',          (select count(*) from anki_compat.notes),
  'cards',          (select count(*) from anki_compat.cards),
  'decks',          (select count(*) from anki_compat.decks),
  'notetypes',      (select count(*) from anki_compat.notetypes),
  'notetypes_used', (select count(distinct mid) from anki_compat.notes),
  'templates',      (select count(*) from anki_compat.templates),
  'fields',         (select count(*) from anki_compat.fields),
  'revlog',         (select count(*) from anki_compat.revlog),
  'graves',         (select count(*) from anki_compat.graves),
  'cards_new',      (select count(*) from anki_compat.cards where type = 0),
  'cards_learning', (select count(*) from anki_compat.cards where type = 1),
  'cards_review',   (select count(*) from anki_compat.cards where type = 2),
  'cards_suspended',(select count(*) from anki_compat.cards where queue = -1),
  'tags',           (select count(distinct t) from anki_compat.notes,
                        unnest(string_to_array(trim(both ' ' from tags), ' ')) as t
                      where t <> ''),
  'media_index',    (select count(*) from anki_compat.media_index),
  'media_bytes',    (select sum(size) from anki_compat.media_index),
  'collection_crt', (select crt from anki_compat.col),
  'deck_names',     (select jsonb_agg(name order by id) from anki_compat.decks),
  'sample_review_cards', (select jsonb_agg(x) from (
      select c.id, n.guid, c.due, c.ivl, c.factor, c.reps, c.lapses
      from anki_compat.cards c join anki_compat.notes n on n.id = c.nid
      where c.type = 2 order by c.id limit 5) x)
));
