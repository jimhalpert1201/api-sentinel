import statistics
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.check_result import CheckResult
from app.models.monitor import Monitor
from app.schemas.metrics import MetricSummary, MonitorMetricsResponse, TimeSeriesPoint


def _compute_latency_percentiles(
    db: Session,
    monitor_id,
    cutoff: datetime,
    successful_checks: int,
) -> tuple[float | None, float | None, float | None]:
    """
    Compute p50/p95/p99 response latencies for successful checks in the window.

    Uses PostgreSQL `percentile_cont` when connected to Postgres and falls back
    to single-column `statistics.quantiles` on SQLite.
    """
    if successful_checks <= 0:
        return None, None, None

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect_name == "postgresql":
        p50_raw, p95_raw, p99_raw = (
            db.query(
                func.percentile_cont(0.50).within_group(CheckResult.response_time_ms),
                func.percentile_cont(0.95).within_group(CheckResult.response_time_ms),
                func.percentile_cont(0.99).within_group(CheckResult.response_time_ms),
            )
            .filter(
                CheckResult.monitor_id == monitor_id,
                CheckResult.checked_at >= cutoff,
                CheckResult.is_successful.is_(True),
            )
            .one()
        )
        return (
            round(float(p50_raw), 2) if p50_raw is not None else None,
            round(float(p95_raw), 2) if p95_raw is not None else None,
            round(float(p99_raw), 2) if p99_raw is not None else None,
        )

    latencies = [
        float(row[0])
        for row in db.query(CheckResult.response_time_ms)
        .filter(
            CheckResult.monitor_id == monitor_id,
            CheckResult.checked_at >= cutoff,
            CheckResult.is_successful.is_(True),
        )
        .all()
    ]
    if not latencies:
        return None, None, None
    if len(latencies) == 1:
        val = round(latencies[0], 2)
        return val, val, val

    quantiles = statistics.quantiles(latencies, n=100, method="inclusive")
    return round(quantiles[49], 2), round(quantiles[94], 2), round(quantiles[98], 2)


def get_monitor_metrics(
    db: Session,
    monitor: Monitor,
    window: str = "24h",
) -> MonitorMetricsResponse:
    """
    Calculate dynamic uptime percentage, response time percentiles, and contiguous
    chart series buckets for a given monitor over a sliding time window (24h, 7d, 30d).
    """
    now = datetime.now(UTC)

    # Determine time window cutoff and bucket structure
    if window == "7d":
        cutoff = now - timedelta(days=7)
        bucket_delta = timedelta(days=1)
        num_buckets = 7
    elif window == "30d":
        cutoff = now - timedelta(days=30)
        bucket_delta = timedelta(days=1)
        num_buckets = 30
    else:  # default "24h"
        window = "24h"
        cutoff = now - timedelta(hours=24)
        bucket_delta = timedelta(hours=1)
        num_buckets = 24

    # Aggregate summary metrics directly in the database
    total_raw, succ_raw, avg_raw = (
        db.query(
            func.count(CheckResult.id),
            func.sum(case((CheckResult.is_successful.is_(True), 1), else_=0)),
            func.avg(
                case(
                    (CheckResult.is_successful.is_(True), CheckResult.response_time_ms),
                    else_=None,
                )
            ),
        )
        .filter(
            CheckResult.monitor_id == monitor.id,
            CheckResult.checked_at >= cutoff,
        )
        .one()
    )

    total_checks = int(total_raw or 0)
    successful_checks = int(succ_raw or 0)
    failed_checks = total_checks - successful_checks
    uptime_percentage = (
        round((successful_checks / total_checks) * 100.0, 2) if total_checks > 0 else 100.0
    )
    avg_latency = round(float(avg_raw), 2) if avg_raw is not None else None
    p50_latency, p95_latency, p99_latency = _compute_latency_percentiles(
        db=db,
        monitor_id=monitor.id,
        cutoff=cutoff,
        successful_checks=successful_checks,
    )

    summary = MetricSummary(
        total_checks=total_checks,
        successful_checks=successful_checks,
        failed_checks=failed_checks,
        uptime_percentage=uptime_percentage,
        avg_response_time_ms=avg_latency,
        p50_response_time_ms=p50_latency,
        p95_response_time_ms=p95_latency,
        p99_response_time_ms=p99_latency,
    )

    # Accumulate contiguous chronological time-series buckets in O(N)
    bucket_totals = [0] * num_buckets
    bucket_successes = [0] * num_buckets
    bucket_latency_sums = [0.0] * num_buckets

    if total_checks > 0:
        raw_checks = (
            db.query(
                CheckResult.is_successful,
                CheckResult.response_time_ms,
                CheckResult.checked_at,
            )
            .filter(
                CheckResult.monitor_id == monitor.id,
                CheckResult.checked_at >= cutoff,
            )
            .all()
        )
        window_end = cutoff + (num_buckets * bucket_delta)
        for is_succ, resp_ms, checked_at in raw_checks:
            ts = checked_at.replace(tzinfo=UTC) if checked_at.tzinfo is None else checked_at
            if ts < cutoff or ts > window_end:
                continue
            bucket_idx = int((ts - cutoff) // bucket_delta)
            if bucket_idx >= num_buckets:
                bucket_idx = num_buckets - 1
            bucket_totals[bucket_idx] += 1
            if is_succ:
                bucket_successes[bucket_idx] += 1
                bucket_latency_sums[bucket_idx] += float(resp_ms)

    series: list[TimeSeriesPoint] = []
    for i in range(num_buckets):
        b_start = cutoff + (i * bucket_delta)
        b_end = cutoff + ((i + 1) * bucket_delta)
        b_total = bucket_totals[i]
        if b_total == 0:
            series.append(
                TimeSeriesPoint(
                    bucket_start=b_start,
                    bucket_end=b_end,
                    total_checks=0,
                    uptime_percentage=None,
                    avg_response_time_ms=None,
                )
            )
        else:
            b_succ = bucket_successes[i]
            b_uptime = round((b_succ / b_total) * 100.0, 2)
            b_avg = round(bucket_latency_sums[i] / b_succ, 2) if b_succ > 0 else None
            series.append(
                TimeSeriesPoint(
                    bucket_start=b_start,
                    bucket_end=b_end,
                    total_checks=b_total,
                    uptime_percentage=b_uptime,
                    avg_response_time_ms=b_avg,
                )
            )

    return MonitorMetricsResponse(
        monitor_id=monitor.id,
        window=window,
        summary=summary,
        series=series,
    )


def prune_old_check_results(
    db: Session,
    retention_days: int = settings.check_retention_days,
    batch_size: int = 5000,
) -> int:
    """
    Delete historical `CheckResult` rows older than `retention_days` in bounded batches.

    Returns total deleted row count.
    """
    if retention_days <= 0:
        return 0

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    total_deleted = 0

    while True:
        batch_ids = [
            row[0]
            for row in db.query(CheckResult.id)
            .filter(CheckResult.checked_at < cutoff)
            .limit(batch_size)
            .all()
        ]
        if not batch_ids:
            break

        deleted = (
            db.query(CheckResult)
            .filter(CheckResult.id.in_(batch_ids))
            .delete(synchronize_session=False)
        )
        db.commit()
        total_deleted += int(deleted or 0)

    return total_deleted
