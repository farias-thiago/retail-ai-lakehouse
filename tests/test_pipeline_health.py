"""Credits per day and service, as the Pipeline health page shows them (retail_lakehouse.pipeline_health)."""

from retail_lakehouse.pipeline_health import credits_by_service


def test_cloud_services_are_billed_after_the_daily_adjustment():
    metering = [
        {"day": "2026-12-23", "service": "WAREHOUSE_METERING", "compute": 3.9, "cloud": 0.4, "adjustment": -0.39,
         "billed": 3.91},
        {"day": "2026-12-23", "service": "AI_FUNCTIONS", "compute": 7.5, "cloud": 0.0, "adjustment": 0.0,
         "billed": 7.5},
        {"day": "2026-12-24", "service": "WAREHOUSE_METERING", "compute": 0.0, "cloud": 0.11, "adjustment": 0.0,
         "billed": 0.11},
    ]  # fmt: skip
    out = credits_by_service(metering)
    assert out[0] == {"day": "2026-12-23", "compute": 3.9, "cloud_services": 0.01, "ai": 7.5}
    # an idle day: no compute, so none of the cloud services is free
    assert out[1] == {"day": "2026-12-24", "compute": 0.0, "cloud_services": 0.11, "ai": 0.0}
