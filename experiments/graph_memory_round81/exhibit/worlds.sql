CREATE TEMP TABLE possible AS
SELECT w.mask, w.cardinality, COALESCE(SUM(price), 0) AS fee
FROM world AS w LEFT JOIN fees AS f ON f.gid >= 0 AND (w.mask & (1 << f.gid)) != 0
WHERE w.mask <= (SELECT full FROM config) GROUP BY w.mask;

CREATE TEMP TABLE ranking AS
WITH summed AS (
    SELECT w.mask, g.file, SUM(g.vote) AS score, MAX(g.latest) AS latest
    FROM possible AS w JOIN group_stats AS g ON g.gid < 0 OR (w.mask & (1 << g.gid)) != 0
    GROUP BY w.mask, g.file
)
SELECT mask, file, score, latest,
       ROW_NUMBER() OVER (PARTITION BY mask ORDER BY score DESC, latest DESC) AS position
FROM summed;
CREATE UNIQUE INDEX rank_by_file ON ranking(mask, file);
CREATE UNIQUE INDEX rank_by_position ON ranking(mask, position);

-- A zero severity means that this retained world satisfies the contract.
CREATE TEMP TABLE severity AS
WITH original AS (SELECT * FROM ranking WHERE mask = (SELECT full FROM config) AND position <= 3),
per_file AS (
    SELECT w.mask, o.position AS expected, r.position AS actual
    FROM possible AS w CROSS JOIN original AS o LEFT JOIN ranking AS r ON r.mask = w.mask AND r.file = o.file
)
SELECT mask, 'leader' AS contract,
       MAX(CASE WHEN expected = 1 THEN COALESCE(actual, 1 + (SELECT COUNT(*) FROM file_stats)) - 1 ELSE 0 END) AS errors
FROM per_file GROUP BY mask
UNION ALL
SELECT mask, 'set', SUM(CASE WHEN actual IS NULL OR actual > 3 THEN 1 ELSE 0 END) FROM per_file GROUP BY mask
UNION ALL
SELECT mask, 'ordered', SUM(CASE WHEN actual IS NULL OR actual != expected THEN 1 ELSE 0 END) FROM per_file GROUP BY mask;

CREATE TEMP VIEW certificate AS
SELECT p.mask, p.cardinality, p.fee, s.contract, COUNT(*) AS compatible,
       SUM(CASE WHEN s.errors > 0 THEN 1 ELSE 0 END) AS failures
FROM possible AS p JOIN severity AS s ON (s.mask & p.mask) = p.mask
GROUP BY p.mask, s.contract;
