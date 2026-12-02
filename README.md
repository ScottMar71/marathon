# Garmin activity platform

Local warehouse for one Garmin Connect account. Activities are pulled with Garmin's Personal API, stored as raw JSON and FIT ZIPs, and queried from Postgres.

The API key stays in `~/.config/garmin/connect-personal-api-key`. It is not part of this project.

## Setup

```shell
export PATH="$HOME/.local/bin:$PATH"
docker compose up -d
uv run garmin-platform migrate
uv run garmin-platform status
```

`status` prints the token expiry and account timezone. It does not print the key or the token.

## Sync

```shell
uv run garmin-platform sync
uv run garmin-platform backfill
uv run garmin-platform backfill --start 2024-01-01 --end 2024-01-31
```

`sync` re-reads the last 21 days. `backfill` walks from `BACKFILL_START` and skips days already stored. Set `GARMIN_KEY_EXPIRES_ON` in `.env` when you know the key expiry so `status` can warn you.

## Tests

```shell
uv run pytest
```

Training questions live in `v_weekly_run_volume`, `v_long_runs`, and `v_km_splits`.
