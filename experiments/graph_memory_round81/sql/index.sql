INSERT INTO group_stats
SELECT file, gid, SUM(vote), MAX(latest) FROM mention GROUP BY file, gid;
INSERT INTO file_stats
SELECT file, SUM(vote), MAX(latest) FROM group_stats GROUP BY file;
CREATE INDEX file_order ON file_stats (vote DESC, latest DESC);
PRAGMA query_only = ON;
