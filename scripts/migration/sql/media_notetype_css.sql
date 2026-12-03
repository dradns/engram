-- Engram's stored note type configs, for the media reference scan of templates and CSS
-- (`_`-prefixed assets such as fonts are referenced from CSS, not from note fields). One JSON
-- object per line for the same reason as media_source_refs.sql.
select jsonb_build_object('id', id, 'name', name, 'config', config_json)::text from note_types order by id;
