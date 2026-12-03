-- Engram-side facts after the import, as one JSON object.
-- Used by 05_verify.sh. Card and note counts exclude soft-deleted rows.

select jsonb_pretty(jsonb_build_object(
  'notes',        (select count(*) from notes where deleted_at is null),
  'cards',        (select count(*) from cards where deleted_at is null),
  'decks',        (select count(*) from decks),
  'deck_names',   (select jsonb_agg(name order by id) from decks),
  'deck_paths',   (select jsonb_agg(distinct deck_path) from cards where deck_path is not null),
  'note_types',   (select count(*) from note_types),
  'presets',      (select count(*) from presets),
  'tags',         (select count(distinct tag)
                     from notes n, json_array_elements_text(n.tags_json::json) as tag
                    where n.deleted_at is null),
  'reviews',      (select count(*) from reviews),
  'states',       (select count(*) from card_states),
  'states_new',      (select count(*) from card_states where state = 'new'),
  'states_learning', (select count(*) from card_states where state = 'learning'),
  'states_review',   (select count(*) from card_states where state = 'review'),
  'states_suspended',(select count(*) from card_states where suspended_at is not null),
  'media',        (select count(*) from media where orphaned_at is null),
  'media_bytes',  (select coalesce(sum(bytes), 0) from media),
  'media_names',  (select count(*) from media_names)
));
