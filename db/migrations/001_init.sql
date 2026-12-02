CREATE TABLE account_settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    timezone text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE activities (
    activity_id bigint PRIMARY KEY,
    activity_name text,
    activity_type_key text,
    activity_subtype_key text,
    start_time_local timestamp,
    start_time_gmt timestamptz,
    distance_m numeric,
    duration_s numeric,
    moving_duration_s numeric,
    elevation_gain_m numeric,
    elevation_loss_m numeric,
    calories numeric,
    avg_hr integer,
    max_hr integer,
    avg_speed_mps numeric,
    max_speed_mps numeric,
    avg_cadence numeric,
    avg_power numeric,
    device_name text,
    search_sha256 text,
    detail_sha256 text,
    workouts_sha256 text,
    fit_sha256 text,
    missing_from_connect boolean NOT NULL DEFAULT false,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX activities_start_time_local_idx ON activities (start_time_local);

CREATE TABLE raw_documents (
    id bigserial PRIMARY KEY,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    resource text NOT NULL,
    activity_id bigint,
    window_start date,
    window_end date,
    http_status integer,
    sha256 text NOT NULL,
    body jsonb
);

CREATE UNIQUE INDEX raw_documents_identity_idx ON raw_documents (
    resource,
    sha256,
    COALESCE(activity_id, 0),
    COALESCE(window_start, DATE '1970-01-01'),
    COALESCE(window_end, DATE '1970-01-01')
);

CREATE TABLE fit_files (
    activity_id bigint NOT NULL,
    sha256 text NOT NULL,
    byte_size bigint NOT NULL,
    relative_path text NOT NULL,
    downloaded_at timestamptz NOT NULL DEFAULT now(),
    parsed_at timestamptz,
    parse_error text,
    PRIMARY KEY (activity_id, sha256)
);

CREATE TABLE laps (
    activity_id bigint NOT NULL,
    lap_index integer NOT NULL,
    start_time timestamp,
    elapsed_s numeric,
    moving_s numeric,
    distance_m numeric,
    avg_hr integer,
    max_hr integer,
    avg_speed_mps numeric,
    avg_cadence numeric,
    avg_power numeric,
    total_ascent_m numeric,
    PRIMARY KEY (activity_id, lap_index)
);

CREATE TABLE samples (
    activity_id bigint NOT NULL,
    sample_index integer NOT NULL,
    elapsed_s numeric,
    distance_m numeric,
    speed_mps numeric,
    altitude_m numeric,
    heart_rate integer,
    cadence numeric,
    power numeric,
    latitude double precision,
    longitude double precision,
    temperature_c numeric,
    PRIMARY KEY (activity_id, sample_index)
);

CREATE TABLE km_splits (
    activity_id bigint NOT NULL,
    split_index integer NOT NULL,
    distance_m numeric NOT NULL,
    duration_s numeric NOT NULL,
    avg_hr numeric,
    avg_cadence numeric,
    elevation_gain_m numeric,
    PRIMARY KEY (activity_id, split_index)
);

CREATE TABLE workouts (
    activity_id bigint PRIMARY KEY,
    workout_name text,
    manufacturer text,
    sport text,
    steps jsonb NOT NULL,
    sha256 text NOT NULL
);

CREATE TABLE sync_windows (
    window_start date NOT NULL,
    window_end date NOT NULL,
    status text NOT NULL CHECK (status IN ('success', 'empty', 'failed')),
    activity_count integer,
    attempts integer NOT NULL DEFAULT 1,
    last_error text,
    completed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (window_start, window_end)
);

CREATE TABLE sync_runs (
    id bigserial PRIMARY KEY,
    mode text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status text NOT NULL,
    stats jsonb NOT NULL DEFAULT '{}'::jsonb,
    last_error text
);
