CREATE TABLE mention (
    event INTEGER NOT NULL, pos INTEGER NOT NULL, gid INTEGER NOT NULL,
    file INTEGER NOT NULL, vote INTEGER NOT NULL, latest INTEGER NOT NULL,
    PRIMARY KEY (event, pos)
) WITHOUT ROWID;

CREATE TABLE world (mask INTEGER PRIMARY KEY, cardinality INTEGER NOT NULL);
WITH RECURSIVE tree(mask, depth, cardinality) AS (
    VALUES (0, 0, 0)
    UNION ALL
    SELECT t.mask | (b.bit << t.depth), t.depth + 1, t.cardinality + b.bit
    FROM tree AS t CROSS JOIN (SELECT 0 AS bit UNION ALL SELECT 1) AS b
    WHERE t.depth < 8
)
INSERT INTO world SELECT mask, cardinality FROM tree WHERE depth = 8;

CREATE TABLE group_stats (
    file INTEGER NOT NULL, gid INTEGER NOT NULL, vote INTEGER NOT NULL, latest INTEGER NOT NULL,
    PRIMARY KEY (file, gid)
) WITHOUT ROWID;
CREATE TABLE file_stats (file INTEGER PRIMARY KEY, vote INTEGER NOT NULL, latest INTEGER NOT NULL);
