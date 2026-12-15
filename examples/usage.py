"""Use an existing Hark session and show daily/monthly usage.

Run with ``HARK_SESSION_TOKEN`` set, or let the SDK load a saved session::

    python examples/usage.py
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from hark import HarkClient


def _show_meter(label: str, meter: Mapping[str, Any] | None) -> None:
    """Print one usage meter without assuming Hark supplied every field."""
    if meter is None:
        print(f"{label}: usage not reported")
        return

    used = meter.get("used")
    limit = meter.get("limit")
    remaining = meter.get("remaining")
    used_percent = meter.get("used_percent")

    if isinstance(remaining, (int, float)) and isinstance(limit, (int, float)):
        percent_text = f" ({used_percent}% used)" if used_percent is not None else ""
        print(f"{label}: {remaining:,.0f} of {limit:,.0f} tokens remaining{percent_text}")
    elif used is not None:
        print(f"{label}: {used} used; limit not reported")
    else:
        print(f"{label}: usage not reported")

    reset = meter.get("resets_at")
    if reset is not None:
        print(f"  Resets at: {reset}")


def _show_usage(summary: Mapping[str, Any]) -> None:
    """Display plan, daily/monthly token meters, and any feature meters."""
    plan = summary.get("plan")
    if isinstance(plan, Mapping):
        plan_name = plan.get("name") or plan.get("id")
        if plan_name:
            print(f"Plan: {plan_name}")

    usage = summary.get("remaining_usage")
    if not isinstance(usage, Mapping):
        print("Usage details were not included in the billing summary.")
        return

    token_usage = usage.get("hark_tokens")
    if isinstance(token_usage, Mapping):
        _show_meter("Daily", token_usage.get("daily"))
        _show_meter("Monthly", token_usage.get("monthly"))
    else:
        print("Daily/monthly token usage was not reported")

    feature_usage = usage.get("per_feature")
    if isinstance(feature_usage, list) and feature_usage:
        print("Per-feature usage:")
        for feature in feature_usage:
            if not isinstance(feature, Mapping):
                continue
            name = feature.get("feature") or "Feature"
            meter_name = feature.get("meter")
            counter = feature.get("count") or feature.get("hark_tokens") or feature.get("duration_ms")
            if isinstance(counter, Mapping):
                used, limit = counter.get("used"), counter.get("limit")
                unit = meter_name or "units"
                if used is not None and limit is not None:
                    print(f"  {name}: {used} / {limit} {unit}")
                else:
                    print(f"  {name}: usage details unavailable")


def main() -> None:
    """Load the configured session, authenticate it, and display usage."""
    with HarkClient(session_token=os.environ.get("HARK_SESSION_TOKEN")) as client:
        user = client.get_current_user()
        print(f"Signed in as {user.name or user.email or 'Hark user'}")

        summary = client.settings.get_billing_summary()
        _show_usage({**summary.raw, "remaining_usage": summary.remaining_usage})


if __name__ == "__main__":
    main()
