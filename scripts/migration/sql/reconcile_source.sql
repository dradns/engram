-- Source-side facts of the Anki snapshot (schema anki_compat) for the deterministic
-- reconciliation report (08_reconcile.sh / reconcile.py).
--
-- The report is a pure function of both databases and of the package build: no timestamps,
-- every list sorted, so two runs over the same inputs produce byte-identical output.

select jsonb_pretty(jsonb_build_object(
  'notes',   (select count(*) from anki_compat.notes),
  'cards',   (select count(*) from anki_compat.cards),
  'revlog',  (select count(*) from anki_compat.revlog),
  'graves',  (select count(*) from anki_compat.graves),
  'collection_crt', (select crt from anki_compat.col),
  'decks', (select jsonb_agg(jsonb_build_object(
      'id', d.id, 'name', d.name, 'cards', c.cards, 'notes', c.notes) order by d.id)
    from anki_compat.decks d
    join (select did, count(*) cards, count(distinct nid) notes
            from anki_compat.cards group by did) c on c.did = d.id),
  'decks_without_cards', (select jsonb_agg(jsonb_build_object('id', id, 'name', name) order by id)
    from anki_compat.decks
   where id not in (select did from anki_compat.cards)),
  'notetypes_total', (select count(*) from anki_compat.notetypes),
  'notetypes_used', (select jsonb_agg(jsonb_build_object(
      'id', nt.id, 'name', nt.name, 'notes', n.notes) order by nt.id)
    from anki_compat.notetypes nt
    join (select mid, count(*) notes from anki_compat.notes group by mid) n on n.mid = nt.id),
  'fields_total',    (select count(*) from anki_compat.fields),
  'fields_used',     (select count(*) from anki_compat.fields
                       where ntid in (select distinct mid from anki_compat.notes)),
  'templates_total', (select count(*) from anki_compat.templates),
  'templates_used',  (select count(*) from anki_compat.templates
                       where ntid in (select distinct mid from anki_compat.notes)),
  'tags_distinct', (select count(*) from (
      select distinct t from anki_compat.notes,
        unnest(string_to_array(trim(both ' ' from tags), ' ')) as t where t <> '') x),
  'notes_with_tags', (select count(*) from anki_compat.notes where trim(both ' ' from tags) <> ''),
  'cards_new',       (select count(*) from anki_compat.cards where type = 0),
  'cards_learning',  (select count(*) from anki_compat.cards where type = 1),
  'cards_review',    (select count(*) from anki_compat.cards where type = 2),
  'cards_relearning',(select count(*) from anki_compat.cards where type = 3),
  'cards_suspended', (select count(*) from anki_compat.cards where queue = -1),
  'cards_filtered',  (select count(*) from anki_compat.cards where odid <> 0),
  'notes_multi_card',(select count(*) from (
      select nid from anki_compat.cards group by nid having count(*) > 1) x),
  'cards_max_per_note', (select coalesce(max(c), 0) from (
      select count(*) c from anki_compat.cards group by nid) x),
  'media_names',     (select count(*) from anki_compat.media_index),
  'media_bytes',     (select sum(size) from anki_compat.media_index),
  'media_names_lowercased', (select count(*) from anki_compat.media_index where fname <> lower(fname)),
  'media_names_distinct_lower', (select count(distinct lower(fname)) from anki_compat.media_index)
));
