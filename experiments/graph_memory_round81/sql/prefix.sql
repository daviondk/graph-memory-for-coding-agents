-- Only groups containing the leader can improve a rival's margin when withdrawn.
WITH leader AS MATERIALIZED (
    SELECT file, vote FROM file_stats ORDER BY vote DESC, latest DESC LIMIT 1
),
changes AS (
    SELECT f.file, f.vote - l.vote AS initial, a.gid,
           a.vote - COALESCE(b.vote, 0) AS gain,
           CASE WHEN a.latest > COALESCE(b.latest, 0) THEN a.latest ELSE -b.latest END AS tie_gain
    FROM leader AS l JOIN file_stats AS f ON f.file <> l.file
    JOIN group_stats AS a ON a.file = l.file AND a.gid >= 0
    LEFT JOIN group_stats AS b ON b.file = f.file AND b.gid = a.gid
),
prefix AS MATERIALIZED (
    SELECT file, initial + SUM(gain) OVER w AS margin,
           SUM(1 << gid) OVER w AS mask, COUNT(*) OVER w AS cardinality
    FROM changes WHERE gain > 0 OR (gain = 0 AND tie_gain > 0)
    WINDOW w AS (PARTITION BY file ORDER BY gain DESC, tie_gain DESC, gid DESC
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
),
best AS (
    SELECT p.file, MIN(256 * p.cardinality + p.mask) AS answer
    FROM prefix AS p
    WHERE p.margin > 0 OR (p.margin = 0 AND
        COALESCE((SELECT MAX(s.latest) FROM group_stats AS s
                  WHERE s.file = p.file AND (s.gid < 0 OR (p.mask & (1 << s.gid)) = 0)), 0)
        >
        COALESCE((SELECT MAX(s.latest) FROM group_stats AS s
                  WHERE s.file = (SELECT file FROM leader)
                    AND (s.gid < 0 OR (p.mask & (1 << s.gid)) = 0)), 0))
    GROUP BY p.file
)
SELECT l.file AS leader, f.file AS rival, b.answer >> 8 AS distance, b.answer & 255 AS witness
FROM leader AS l JOIN file_stats AS f ON f.file <> l.file
LEFT JOIN best AS b ON b.file = f.file ORDER BY f.file;
