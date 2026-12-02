-- :prune=0 enumerates all masks. :prune=1 enumerates only subsets of the leader's sources.
WITH leader AS MATERIALIZED (
    SELECT file FROM file_stats ORDER BY vote DESC, latest DESC LIMIT 1
),
leader_groups AS (
    SELECT COALESCE(SUM(1 << gid), 0) AS bits
    FROM group_stats WHERE file = (SELECT file FROM leader) AND gid >= 0
),
usable AS MATERIALIZED (
    SELECT mask, cardinality FROM world
    WHERE mask < :world_count AND (:prune = 0 OR (mask & ~(SELECT bits FROM leader_groups)) = 0)
),
scores AS MATERIALIZED (
    SELECT w.mask, s.file, SUM(s.vote) AS vote, MAX(s.latest) AS latest
    FROM usable AS w JOIN group_stats AS s ON s.gid < 0 OR (w.mask & (1 << s.gid)) = 0
    GROUP BY w.mask, s.file
),
leader_scores AS MATERIALIZED (
    SELECT s.mask, s.vote, s.latest FROM scores AS s WHERE s.file = (SELECT file FROM leader)
),
best AS (
    SELECT s.file, MIN(256 * w.cardinality + w.mask) AS answer
    FROM scores AS s JOIN usable AS w ON w.mask = s.mask
    LEFT JOIN leader_scores AS old ON old.mask = s.mask
    WHERE s.file <> (SELECT file FROM leader)
      AND (s.vote, s.latest) > (COALESCE(old.vote, 0), COALESCE(old.latest, 0))
    GROUP BY s.file
)
SELECT l.file AS leader, f.file AS rival, b.answer >> 8 AS distance, b.answer & 255 AS witness
FROM leader AS l JOIN file_stats AS f ON f.file <> l.file
LEFT JOIN best AS b ON b.file = f.file ORDER BY f.file;
