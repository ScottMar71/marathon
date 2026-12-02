CREATE VIEW v_weekly_run_volume AS
SELECT
    date_trunc('week', start_time_local)::date AS week_start,
    count(*)::integer AS run_count,
    coalesce(sum(distance_m), 0) AS distance_m,
    coalesce(sum(duration_s), 0) AS duration_s,
    max(distance_m) AS longest_distance_m
FROM activities
WHERE missing_from_connect = false
  AND (
      activity_type_key LIKE '%running%'
      OR activity_type_key IN ('virtual_run', 'ultra_run', 'track_running')
  )
GROUP BY 1;

CREATE VIEW v_long_runs AS
SELECT
    activity_id,
    activity_name,
    activity_type_key,
    start_time_local,
    distance_m,
    duration_s,
    avg_hr,
    elevation_gain_m
FROM activities
WHERE missing_from_connect = false
  AND (
      activity_type_key LIKE '%running%'
      OR activity_type_key IN ('virtual_run', 'ultra_run', 'track_running')
  )
  AND (distance_m >= 16000 OR duration_s >= 5400);

CREATE VIEW v_km_splits AS
SELECT
    s.activity_id,
    a.activity_name,
    a.start_time_local,
    s.split_index,
    s.distance_m,
    s.duration_s,
    s.avg_hr,
    s.avg_cadence,
    s.elevation_gain_m
FROM km_splits AS s
JOIN activities AS a ON a.activity_id = s.activity_id
WHERE a.missing_from_connect = false;
