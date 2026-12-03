-- Engram-side facts for the deterministic reconciliation report (08_reconcile.sh /
-- reconcile.py). Counts cover soft-deleted rows on purpose: the reconciliation has to see
-- hidden duplicates, not only the rows a reader shows.
--
-- deck_path is the flattened Anki deck label carried per card; the distinct values are the
-- navigation replacement for the Anki deck tree (see MIGRATION_POC.md §deck mapping).

select jsonb_pretty(jsonb_build_object(
  'notes',            (select count(*) from notes),
  'notes_soft_deleted', (select count(*) from notes where deleted_at is not null),
  'notes_external_ref', (select count(*) from notes where external_ref is not null),
  'notes_without_external_ref', (select count(*) from notes where external_ref is null),
  'notes_duplicate_external_ref', (select coalesce(sum(c - 1), 0) from (
      select external_ref, count(*) c from notes
       where external_ref is not null group by external_ref having count(*) > 1) x),
  'cards',            (select count(*) from cards),
  'cards_soft_deleted', (select count(*) from cards where deleted_at is not null),
  'cards_duplicate_note_template', (select coalesce(sum(c - 1), 0) from (
      select note_id, template, count(*) c from cards group by 1, 2 having count(*) > 1) x),
  'cards_without_note', (select count(*) from cards c
      left join notes n on n.id = c.note_id where n.id is null),
  'cards_max_per_note', (select coalesce(max(c), 0) from (
      select note_id, count(*) c from cards group by note_id) x),
  'card_states',      (select count(*) from card_states),
  'cards_without_state', (select count(*) from cards c
      left join card_states s on s.card_id = c.id
      where s.card_id is null),
  'states_without_card', (select count(*) from card_states s
      left join cards c on c.id = s.card_id where c.id is null),
  'states_new',       (select count(*) from card_states where state = 'new'),
  'states_learning',  (select count(*) from card_states where state = 'learning'),
  'states_review',    (select count(*) from card_states where state = 'review'),
  'states_relearning',(select count(*) from card_states where state = 'relearning'),
  'states_suspended', (select count(*) from card_states where suspended_at is not null),
  'reviews',          (select count(*) from reviews),
  'reviews_duplicate_key', (select coalesce(sum(c - 1), 0) from (
      select card_id, reviewed_at, rating, count(*) c from reviews
       group by 1, 2, 3 having count(*) > 1) x),
  'reviews_without_card', (select count(*) from reviews r
      left join cards c on c.id = r.card_id where c.id is null),
  'decks', (select jsonb_agg(jsonb_build_object(
      'id', d.id, 'public_id', d.public_id, 'name', d.name,
      'notes', (select count(*) from notes n where n.deck_id = d.id),
      'cards', (select count(*) from cards c join notes n on n.id = c.note_id
                 where n.deck_id = d.id)) order by d.id)
    from decks d),
  'deck_paths', (select jsonb_agg(jsonb_build_object(
      'path', x.path, 'cards', x.cards, 'notes', x.notes) order by x.path)
    from (select coalesce(c.deck_path, '') path, count(*) cards, count(distinct c.note_id) notes
            from cards c join notes n on n.id = c.note_id
           group by coalesce(c.deck_path, '')) x),
  'note_types', (select jsonb_agg(jsonb_build_object(
      'id', nt.id, 'name', nt.name,
      'origin', coalesce((nt.config_json::jsonb -> 'anki_origin' ->> 'notetype_id')::bigint, 0),
      'notes', (select count(*) from notes n where n.note_type_id = nt.id)) order by nt.id)
    from note_types nt),
  'note_type_duplicate_identity', (select coalesce(sum(c - 1), 0) from (
      select nt.name, (nt.config_json::jsonb -> 'anki_origin' ->> 'notetype_id') origin,
             count(*) c
        from note_types nt group by 1, 2 having count(*) > 1) x),
  'presets',          (select count(*) from presets),
  'tags_distinct',    (select count(distinct tag) from notes n,
                        json_array_elements_text(n.tags_json::json) as tag),
  'media',            (select count(*) from media),
  'media_bytes',      (select coalesce(sum(bytes), 0) from media),
  'media_orphaned',   (select count(*) from media where orphaned_at is not null),
  'media_orphaned_bytes', (select coalesce(sum(bytes), 0) from media where orphaned_at is not null),
  'media_names',      (select count(*) from media_names),
  'media_names_dangling', (select count(*) from media_names mn
      left join media m on m.sha256 = mn.sha256 where m.sha256 is null),
  'media_without_name', (select count(*) from media m
      left join media_names mn on mn.sha256 = m.sha256 where mn.sha256 is null)
));
