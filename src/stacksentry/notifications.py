"""Incident notification delivery for operator-configured channels."""

from __future__ import annotations

import asyncio
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlsplit

import httpx

from stacksentry.storage import Storage

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


@dataclass(frozen=True, slots=True)
class NotificationTarget:
    channel: str
    kind: str
    destination: str


def _items(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


def configured_targets() -> list[NotificationTarget]:
    targets = [
        NotificationTarget("webhook", "webhook", url)
        for url in _items("STACKSENTRY_WEBHOOK_URLS")
    ]
    targets.extend(
        NotificationTarget("discord", "discord", url)
        for url in _items("STACKSENTRY_DISCORD_WEBHOOK_URLS")
    )
    return targets


def email_is_configured() -> bool:
    required = ("STACKSENTRY_SMTP_HOST", "STACKSENTRY_EMAIL_FROM", "STACKSENTRY_EMAIL_TO")
    return all(os.environ.get(name, "").strip() for name in required)


class NotificationDispatcher:
    """Deliver incident transitions without allowing provider failures to stop checks."""

    def __init__(
        self,
        storage: Storage,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.storage = storage
        self.http_transport = http_transport

    async def dispatch(self, events: list[dict[str, Any]]) -> None:
        targets = configured_targets()
        if email_is_configured():
            targets.append(NotificationTarget("email", "email", "smtp"))
        if not targets:
            return

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0),
            follow_redirects=False,
            transport=self.http_transport,
        ) as client:
            for event in events:
                for target in targets:
                    await self._deliver(client, target, event)

    async def _deliver(
        self,
        client: httpx.AsyncClient,
        target: NotificationTarget,
        event: dict[str, Any],
    ) -> None:
        error: str | None = None
        delivered_at: str | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                if target.kind == "email":
                    await asyncio.to_thread(self._send_email, event)
                else:
                    await self._send_http(client, target, event)
                delivered_at = datetime.now(UTC).isoformat(timespec="seconds")
                error = None
                break
            except ValueError as exc:
                error = str(exc)[:500]
                break
            except (httpx.HTTPError, OSError, smtplib.SMTPException) as exc:
                error = str(exc)[:500]
                if attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(0.25 * attempt)

        status = "delivered" if delivered_at else "failed"
        self.storage.record_notification_delivery(
            channel=target.channel,
            event_type=event["event_type"],
            monitor_id=event["monitor_id"],
            status=status,
            attempts=attempt,
            error=error,
            delivered_at=delivered_at,
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        if error:
            logger.warning(
                "Notification delivery failed: channel=%s event=%s error=%s",
                target.channel,
                event["event_type"],
                error,
            )

    async def _send_http(
        self,
        client: httpx.AsyncClient,
        target: NotificationTarget,
        event: dict[str, Any],
    ) -> None:
        if not target.destination.startswith("https://"):
            raise ValueError("Notification webhook URLs must use HTTPS")
        payload = self._payload(event)
        if target.kind == "discord":
            payload = self._discord_payload(event)
        response = await client.post(target.destination, json=payload)
        response.raise_for_status()

    @staticmethod
    def _discord_payload(event: dict[str, Any]) -> dict[str, Any]:
        opened = event["event_type"] == "incident.opened"
        monitor_url = event["url"]
        host = urlsplit(monitor_url).hostname or "Monitored service"
        thumbnail = f"https://www.google.com/s2/favicons?domain={host}&sz=128"
        return {
            "content": (
                "🚨 StackSentry incident alert"
                if opened
                else "✅ StackSentry recovery alert"
            ),
            "embeds": [{
                "title": (
                    f'{"Incident opened" if opened else "Incident resolved"} · '
                    f'{event["monitor_name"]}'
                ),
                "url": monitor_url if monitor_url.startswith("https://") else None,
                "description": (
                    "A monitored service has crossed its failure threshold."
                    if opened else "The monitored service has recovered."
                ),
                "color": 0xD94848 if opened else 0x269B70,
                "fields": [
                    {"name": "Monitor", "value": str(event["monitor_name"]), "inline": True},
                    {"name": "Incident", "value": f'#{event["incident_id"]}', "inline": True},
                    {"name": "Failure count", "value": str(event["failure_count"]), "inline": True},
                    {"name": "Target", "value": monitor_url[:1024], "inline": False},
                    {"name": "Details", "value": str(event["reason"])[:1024], "inline": False},
                ],
                "thumbnail": {"url": thumbnail},
                "footer": {"text": "StackSentry · Service monitoring"},
                "timestamp": event["occurred_at"],
            }],
            "allowed_mentions": {"parse": []},
        }

    @staticmethod
    def _payload(event: dict[str, Any]) -> dict[str, Any]:
        return {
            "event": event["event_type"],
            "incident_id": event["incident_id"],
            "monitor": {
                "id": event["monitor_id"],
                "name": event["monitor_name"],
                "url": event["url"],
            },
            "occurred_at": event["occurred_at"],
            "reason": event["reason"],
            "failure_count": event["failure_count"],
        }

    @staticmethod
    def _message(event: dict[str, Any]) -> str:
        if event["event_type"] == "incident.opened":
            heading = "🚨 Incident opened"
        else:
            heading = "✅ Incident resolved"
        return (
            f"{heading}: {event['monitor_name']} ({event['url']})\n"
            f"Reason: {event['reason']}\n"
            f"Failures: {event['failure_count']} · "
            f"Time: {event['occurred_at']}"
        )

    @staticmethod
    def _send_email(event: dict[str, Any]) -> None:
        host = os.environ["STACKSENTRY_SMTP_HOST"].strip()
        port = int(os.environ.get("STACKSENTRY_SMTP_PORT", "587"))
        sender = os.environ["STACKSENTRY_EMAIL_FROM"].strip()
        recipients = _items("STACKSENTRY_EMAIL_TO")
        if not 1 <= port <= 65535 or not recipients:
            raise ValueError("SMTP port or recipient configuration is invalid")

        message = EmailMessage()
        message["From"] = sender
        message["To"] = ", ".join(recipients)
        message["Subject"] = (
            f"StackSentry: {event['event_type'].replace('.', ' ')} — "
            f"{event['monitor_name']}"
        )
        message.set_content(NotificationDispatcher._message(event))

        username = os.environ.get("STACKSENTRY_SMTP_USERNAME", "")
        password = os.environ.get("STACKSENTRY_SMTP_PASSWORD", "")
        use_ssl = os.environ.get("STACKSENTRY_SMTP_SSL", "").lower() in {"1", "true", "yes"}
        use_starttls = os.environ.get("STACKSENTRY_SMTP_STARTTLS", "true").lower() not in {
            "0", "false", "no",
        }
        if use_ssl:
            with smtplib.SMTP_SSL(
                host, port, context=ssl.create_default_context(), timeout=10
            ) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
            return

        with smtplib.SMTP(host, port, timeout=10) as smtp:
            if use_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
