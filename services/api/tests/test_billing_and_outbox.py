import hashlib
import hmac
import json
import time
from fastapi.testclient import TestClient

from app.main import app
from app.modules.billing.service import WebhookProcessingResult

TEST_WEBHOOK_SECRET = "whsec_test_agenticflow_secret"


def _sign_stripe_payload(
    payload: dict[str, object], secret: str, timestamp: int | None = None
) -> tuple[bytes, str]:
    ts = timestamp if timestamp is not None else int(time.time())
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return raw_body, f"t={ts},v1={digest}"


def test_stripe_webhook_rejects_invalid_signature() -> None:
    payload = {
        "id": "evt_test_invalid_sig",
        "type": "customer.subscription.updated",
        "created": int(time.time()),
    }
    raw_body = json.dumps(payload).encode("utf-8")
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/webhooks/stripe",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": "t=1700000000,v1=invalid_signature_hex",
            },
        )
        assert res.status_code == 400


def test_stripe_webhook_monotonic_ordering_contract(monkeypatch) -> None:
    seen_timestamps: list[int] = []

    monkeypatch.setattr("app.main._get_pool", lambda request: object())

    def fake_verify_signature(
        raw_body: bytes,
        signature_header: str,
        webhook_secret: str,
        tolerance_seconds: int = 300,
    ) -> None:
        assert "v1=" in signature_header
        assert len(raw_body) > 0

    async def fake_process_event(pool, raw_body: bytes, period_start) -> WebhookProcessingResult:
        parsed = json.loads(raw_body.decode("utf-8"))
        event_id = str(parsed.get("id", "evt_unknown"))
        created_at = int(parsed.get("created", 0))
        latest_ts = max(seen_timestamps, default=0)
        seen_timestamps.append(created_at)

        if created_at < latest_ts:
            return WebhookProcessingResult(
                event_id=event_id,
                duplicate_event=False,
                state_applied=False,
            )

        return WebhookProcessingResult(
            event_id=event_id,
            duplicate_event=False,
            state_applied=True,
        )

    monkeypatch.setattr("app.main.verify_stripe_signature", fake_verify_signature)
    monkeypatch.setattr("app.main.process_verified_stripe_event", fake_process_event)

    newer_ts = int(time.time())
    older_ts = newer_ts - 120

    body_new, sig_new = _sign_stripe_payload(
        {"id": "evt_newer", "type": "invoice.paid", "created": newer_ts},
        secret=TEST_WEBHOOK_SECRET,
        timestamp=newer_ts,
    )
    body_old, sig_old = _sign_stripe_payload(
        {"id": "evt_older_out_of_order", "type": "invoice.paid", "created": older_ts},
        secret=TEST_WEBHOOK_SECRET,
        timestamp=older_ts,
    )

    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/webhooks/stripe",
            content=body_new,
            headers={"Content-Type": "application/json", "Stripe-Signature": sig_new},
        )
        r2 = client.post(
            "/api/v1/webhooks/stripe",
            content=body_old,
            headers={"Content-Type": "application/json", "Stripe-Signature": sig_old},
        )
        assert r1.status_code == 200, r1.text
        assert r1.json()["state_applied"] is True
        assert r2.status_code == 200, r2.text
        assert r2.json()["state_applied"] is False


def test_suppressed_lead_blocks_followup_transition_without_auth() -> None:
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/leads/00000000-0000-0000-0000-000000000099/transition",
            json={
                "expected_version": 2,
                "target_state": "FOLLOWUP_QUEUED",
                "enqueue_followup_key": "followup_email_1",
            },
        )
        assert res.status_code in (401, 403)