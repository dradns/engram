-- The collection's media index: file name and size. No content hash: Anki stores sha1, Engram stores
-- sha256, and the byte-level proof is media_verify.py comparing the local files with Engram's table.
select fname, size from anki_compat.media_index order by fname;
