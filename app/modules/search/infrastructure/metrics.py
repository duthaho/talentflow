from prometheus_client import Counter, Histogram

projection_lag = Histogram(
    "talentflow_search_projection_lag_seconds",
    "Event occurrence to successful projection write completion.",
    buckets=(0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 30, 60),
)
stale_hits = Counter(
    "talentflow_search_stale_hits_total", "Search hits discarded during hydration."
)
