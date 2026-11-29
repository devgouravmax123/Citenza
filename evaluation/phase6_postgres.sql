-- Run only in a disposable PostgreSQL database with the vector extension installed.
BEGIN;
SET LOCAL statement_timeout = '20s';
CREATE TEMP TABLE phase6_probe (
    workspace integer, collection integer, document integer,
    passage tsvector, embedding vector(384)
) ON COMMIT DROP;
INSERT INTO phase6_probe
SELECT (n - 1) / 384, (n - 1) / 192, n % 4,
       to_tsvector('english', CASE WHEN n % 7 = 0 THEN 'spectral telemetry retention' ELSE 'calibration optics maintenance' END),
       ARRAY(SELECT sin(n * .3 + dimension * .07)::real FROM generate_series(1, 384) dimension)::vector
FROM generate_series(1, 768) n;
CREATE INDEX ON phase6_probe(workspace, collection, document);
CREATE INDEX ON phase6_probe USING gin(passage);
ANALYZE phase6_probe;

EXPLAIN (ANALYZE, BUFFERS, SUMMARY ON)
SELECT document, ts_rank_cd(passage, query) AS score
FROM phase6_probe, websearch_to_tsquery('english', '"spectral telemetry" retention') query
WHERE workspace = 0 AND collection = 1 AND document != 3 AND passage @@ query
ORDER BY score DESC LIMIT 10;

EXPLAIN (ANALYZE, BUFFERS, SUMMARY ON)
SELECT document, embedding <=> ARRAY(SELECT sin(5 * .3 + dimension * .07)::real
    FROM generate_series(1, 384) dimension)::vector AS distance
FROM phase6_probe WHERE workspace = 0 AND collection = 1 AND document != 3
ORDER BY distance LIMIT 10;

SELECT pg_size_pretty(pg_total_relation_size('phase6_probe')) AS temporary_probe_total_size;
ROLLBACK;
