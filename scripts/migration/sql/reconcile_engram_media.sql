-- Engram's content-addressed media, as two sections: rows (sha256, bytes, orphan mark) and name
-- mappings (deck-scoped name -> sha256). reconcile.py joins through media_names to compare sizes.
select 'media', sha256, bytes, case when orphaned_at is null then '' else 'orphaned' end from media
union all
select 'name', name, 0, sha256 from media_names
order by 1, 2, 3;
