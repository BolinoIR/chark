"""User profile, preferences, device sessions, billing and feedback.

Every settings surface the web app exposes under its in-app Settings pages
was enumerated from the client bundles and mapped here.  Where response
shapes are not yet verified against a live signed-in account, methods return
plain dictionaries (``dict[str, Any]``) so new server fields flow through
unchanged - nothing is dropped or guessed.

Endpoint map (``docs/endpoints.md`` has the full table):

============================  ==============================================
Operation                     Endpoint
============================  ==============================================
Get / update profile          ``GET/PUT /api/profile``
Location preference           ``GET/POST /api/preferences/location``
Marketing-email preference    ``GET/POST /api/preferences/marketing-emails``
Memory preference             ``GET/POST /api/preferences/memory``
Training consent              ``POST /api/training-consent``
List device sessions          ``GET  /api/sessions``
Revoke one / other sessions   ``DELETE /api/sessions/{id}`` / ``DELETE /api/sessions``
Billing summary / options     ``GET /api/billing/summary`` / ``GET /api/billing/options``
Billing portal session        ``POST /api/billing/portal``
Submit feedback               ``POST /api/feedback``
Onboarding prompts/seen       ``GET/POST /api/onboarding/*``
Home cards / weather / panels ``GET/POST /api/home/*``
List connectors / connections ``GET /api/connectors`` + custom and managed-account reads
============================  ==============================================
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from .models import BillingSummary, ConnectionInventory, Connector, SessionInfo, User
from .utils import ServiceBase

log = logging.getLogger("hark.settings")


def _records(payload: Any, key: str) -> list[dict[str, Any]]:
    items = payload.get(key, []) if isinstance(payload, Mapping) else []
    return [dict(item) for item in items if isinstance(item, Mapping)] if isinstance(items, list) else []


def _connection_inventory(
    connector_payload: Any,
    custom_payload: Any,
    credential_payload: Any,
) -> ConnectionInventory:
    return ConnectionInventory(
        connectors=[Connector.from_dict(item) for item in _records(connector_payload, "connectors")],
        custom_connectors=_records(custom_payload, "connectors"),
        managed_accounts=_records(credential_payload, "accounts"),
        managed_logins=_records(credential_payload, "logins"),
        raw={
            "connectors": connector_payload,
            "custom_connectors": custom_payload,
            "managed_credentials": credential_payload,
        },
    )


class SyncSettingsService(ServiceBase):
    """Settings & account operations for :class:`HarkClient`."""

    # ------------------------------------------------------------------
    # Profile
    # ------------------------------------------------------------------
    def get_profile(self) -> User:
        """Fetch your Hark profile (``GET /api/profile``)."""
        payload = self._request_json("GET", "/profile")
        return User.from_dict(payload)

    def update_profile(self, updates: Mapping[str, Any]) -> User:
        """Update profile fields (``PUT /api/profile``).

        The web client sends ``{"updates": {...}}`` - e.g.
        ``{"birthday": "1990-01-01"}`` or ``{"ageCardVerified": "true"}``.
        """
        payload = self._request_json("PUT", "/profile", json={"updates": dict(updates)})
        return User.from_dict(payload)

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------
    def get_location_preference(self) -> dict[str, Any]:
        return self._request_json("GET", "/preferences/location")

    def set_location_preference(self, enabled: bool) -> None:
        self._request_json("POST", "/preferences/location", json={"enabled": enabled})

    def get_marketing_emails_preference(self) -> dict[str, Any]:
        return self._request_json("GET", "/preferences/marketing-emails")

    def set_marketing_emails_preference(self, enabled: bool) -> None:
        self._request_json("POST", "/preferences/marketing-emails", json={"enabled": enabled})

    def get_memory_preference(self) -> dict[str, Any]:
        return self._request_json("GET", "/preferences/memory")

    def set_memory_preference(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._request_json("POST", "/preferences/memory", json=dict(payload))

    def set_training_consent(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Set model-training consent (``POST /api/training-consent``)."""
        return self._request_json("POST", "/training-consent", json=dict(payload))

    # ------------------------------------------------------------------
    # Device sessions (Settings -> Devices)
    # ------------------------------------------------------------------
    def list_device_sessions(self) -> list[SessionInfo]:
        """Sessions/devices signed in to the account (``GET /api/sessions``)."""
        payload = self._request_json("GET", "/sessions")
        items = payload if isinstance(payload, list) else (payload or {}).get("sessions", [])
        return [SessionInfo.from_dict(s) for s in items if isinstance(s, Mapping)]

    def revoke_device_session(self, session_id: str) -> None:
        """Sign out one device (``DELETE /api/sessions/{id}``)."""
        self._request_json("DELETE", f"/sessions/{session_id}")

    def revoke_other_sessions(self) -> None:
        """Sign out every other device (``DELETE /api/sessions``)."""
        self._request_json("DELETE", "/sessions")

    # ------------------------------------------------------------------
    # Connections / integrations
    # ------------------------------------------------------------------
    def list_connections(self) -> ConnectionInventory:
        """List integrations, custom connectors, and managed accounts.

        The Connections page composes three read-only API responses:
        ``GET /api/connectors``, ``GET /api/connectors/custom``, and
        ``GET /api/managed-credentials``.
        """
        connectors = self._request_json("GET", "/connectors")
        custom = self._request_json("GET", "/connectors/custom")
        credentials = self._request_json("GET", "/managed-credentials")
        return _connection_inventory(connectors, custom, credentials)

    # ------------------------------------------------------------------
    # Billing / plans
    # ------------------------------------------------------------------
    def get_billing_summary(self) -> BillingSummary:
        return BillingSummary.from_dict(self._request_json("GET", "/billing/summary"))

    def get_remaining_usage(self) -> dict[str, Any]:
        """Return daily/monthly remaining token and per-feature usage counters."""
        return self.get_billing_summary().remaining_usage

    def get_billing_options(self) -> dict[str, Any]:
        return self._request_json("GET", "/billing/options")

    def create_billing_portal_session(self) -> dict[str, Any]:
        """Start a Stripe-style portal session (``POST /api/billing/portal``)."""
        return self._request_json("POST", "/billing/portal", json={})

    # ------------------------------------------------------------------
    # Feedback & onboarding
    # ------------------------------------------------------------------
    def submit_feedback(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Send feedback to Hark (Settings -> Send Feedback)."""
        return self._request_json("POST", "/feedback", json=dict(payload))

    def get_onboarding_prompts(self) -> dict[str, Any]:
        return self._request_json("GET", "/onboarding/prompts")

    def mark_onboarding_seen(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self._request_json("POST", "/onboarding/seen", json=dict(payload or {}))


class AsyncSettingsService(ServiceBase):
    """Async twin of :class:`SyncSettingsService`."""

    async def get_profile(self) -> User:
        payload = await self._request_json("GET", "/profile")
        return User.from_dict(payload)

    async def update_profile(self, updates: Mapping[str, Any]) -> User:
        payload = await self._request_json("PUT", "/profile", json={"updates": dict(updates)})
        return User.from_dict(payload)

    async def get_location_preference(self) -> dict[str, Any]:
        return await self._request_json("GET", "/preferences/location")

    async def set_location_preference(self, enabled: bool) -> None:
        await self._request_json("POST", "/preferences/location", json={"enabled": enabled})

    async def get_marketing_emails_preference(self) -> dict[str, Any]:
        return await self._request_json("GET", "/preferences/marketing-emails")

    async def set_marketing_emails_preference(self, enabled: bool) -> None:
        await self._request_json("POST", "/preferences/marketing-emails", json={"enabled": enabled})

    async def get_memory_preference(self) -> dict[str, Any]:
        return await self._request_json("GET", "/preferences/memory")

    async def set_memory_preference(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return await self._request_json("POST", "/preferences/memory", json=dict(payload))

    async def set_training_consent(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return await self._request_json("POST", "/training-consent", json=dict(payload))

    async def list_device_sessions(self) -> list[SessionInfo]:
        payload = await self._request_json("GET", "/sessions")
        items = payload if isinstance(payload, list) else (payload or {}).get("sessions", [])
        return [SessionInfo.from_dict(s) for s in items if isinstance(s, Mapping)]

    async def revoke_device_session(self, session_id: str) -> None:
        await self._request_json("DELETE", f"/sessions/{session_id}")

    async def revoke_other_sessions(self) -> None:
        await self._request_json("DELETE", "/sessions")

    async def list_connections(self) -> ConnectionInventory:
        """Async variant: list integrations, custom connectors, and managed accounts."""
        connectors, custom, credentials = await asyncio.gather(
            self._request_json("GET", "/connectors"),
            self._request_json("GET", "/connectors/custom"),
            self._request_json("GET", "/managed-credentials"),
        )
        return _connection_inventory(connectors, custom, credentials)

    async def get_billing_summary(self) -> BillingSummary:
        return BillingSummary.from_dict(await self._request_json("GET", "/billing/summary"))

    async def get_remaining_usage(self) -> dict[str, Any]:
        """Async variant: derive remaining counters from the billing summary."""
        return (await self.get_billing_summary()).remaining_usage

    async def get_billing_options(self) -> dict[str, Any]:
        return await self._request_json("GET", "/billing/options")

    async def create_billing_portal_session(self) -> dict[str, Any]:
        return await self._request_json("POST", "/billing/portal", json={})

    async def submit_feedback(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return await self._request_json("POST", "/feedback", json=dict(payload))

    async def get_onboarding_prompts(self) -> dict[str, Any]:
        return await self._request_json("GET", "/onboarding/prompts")

    async def mark_onboarding_seen(self, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return await self._request_json("POST", "/onboarding/seen", json=dict(payload or {}))
