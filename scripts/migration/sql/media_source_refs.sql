-- Every Anki note field body, for the media reference scan: which file names the collection's
-- notes actually mention (as opposed to what media_index merely lists). One JSON object per line,
-- because field bodies contain newlines and tabs that a TSV row cannot carry.
select jsonb_build_object('guid', guid, 'flds', flds)::text from anki_compat.notes order by guid;
