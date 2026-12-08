"""Unit tests for Supabase ES256 JWKS verification, RBAC permission matrix, clinic scoping, and SLA formulas."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from app.core.config import get_settings
from app.core.staff_auth import (
    RECEPTIONIST_PERMISSIONS,
    SUPERVISOR_PERMISSIONS,
    StaffPrincipal,
    enforce_clinic_scope,
    enforce_queue_scope,
    verify_supabase_staff_jwt,
)
from app.services.handoff_service import compute_sla_deadlines
from app.services.sla_service import compute_sla_flags


def _make_es256_pair():
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key()
    return priv, pub


class _FakeJWKClient:
    def __init__(self, key_map: dict):
        self._key_map = key_map

    def get_signing_key_from_jwt(self, token: str):
        kid = jwt.get_unverified_header(token).get("kid")
        if kid not in self._key_map:
            raise KeyError("Unknown kid")
        return SimpleNamespace(key=self._key_map[kid])


def test_es256_jwt_validation_rejects_tampered_expired_alg_iss_aud(monkeypatch) -> None:
    """Verify strict ES256 JWKS validation and rejection of tampered/expired/wrong-claim tokens."""
    priv1, pub1 = _make_es256_pair()
    priv2, pub2 = _make_es256_pair()
    jwk_client = _FakeJWKClient({"kid-1": pub1})

    settings = get_settings()
    issuer = settings.effective_issuer or "https://example.supabase.co/auth/v1"
    monkeypatch.setattr(settings.__class__, "effective_issuer", property(lambda _s: issuer))
    monkeypatch.setattr(settings.__class__, "effective_jwks_url", property(lambda _s: "https://example.supabase.co/auth/v1/.well-known/jwks.json"))

    sub = str(uuid4())
    now = datetime.now(timezone.utc)
    valid_token = jwt.encode(
        {
            "sub": sub,
            "iss": issuer,
            "aud": "authenticated",
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "role": "authenticated",
        },
        priv1,
        algorithm="ES256",
        headers={"kid": "kid-1"},
    )
    claims = verify_supabase_staff_jwt(valid_token, jwk_client=jwk_client)
    assert claims["sub"] == sub

    # Tampered signature (signed by wrong key priv2)
    tampered = jwt.encode(
        {"sub": sub, "iss": issuer, "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        priv2,
        algorithm="ES256",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(HTTPException) as exc:
        verify_supabase_staff_jwt(tampered, jwk_client=jwk_client)
    assert exc.value.status_code == 401

    # Expired token
    expired = jwt.encode(
        {"sub": sub, "iss": issuer, "aud": "authenticated", "exp": int((now - timedelta(minutes=5)).timestamp())},
        priv1,
        algorithm="ES256",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(HTTPException) as exc_exp:
        verify_supabase_staff_jwt(expired, jwk_client=jwk_client)
    assert exc_exp.value.status_code == 401

    # Wrong issuer
    bad_iss = jwt.encode(
        {"sub": sub, "iss": "https://evil.example/auth/v1", "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        priv1,
        algorithm="ES256",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(HTTPException) as exc_iss:
        verify_supabase_staff_jwt(bad_iss, jwk_client=jwk_client)
    assert exc_iss.value.status_code == 401

    # Wrong audience
    bad_aud = jwt.encode(
        {"sub": sub, "iss": issuer, "aud": "anon", "exp": int((now + timedelta(minutes=10)).timestamp())},
        priv1,
        algorithm="ES256",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(HTTPException) as exc_aud:
        verify_supabase_staff_jwt(bad_aud, jwk_client=jwk_client)
    assert exc_aud.value.status_code == 401

    # HS256 / alg=none downgrade attack rejected
    hs_tok = jwt.encode(
        {"sub": sub, "iss": issuer, "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        "secret",
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc_alg:
        verify_supabase_staff_jwt(hs_tok, jwk_client=jwk_client)
    assert exc_alg.value.status_code == 401

    # Key rotation: rotated key kid-2 accepted cleanly when in JWKS
    jwk_rotated = _FakeJWKClient({"kid-1": pub1, "kid-2": pub2})
    rotated_tok = jwt.encode(
        {"sub": sub, "iss": issuer, "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        priv2,
        algorithm="ES256",
        headers={"kid": "kid-2"},
    )
    assert verify_supabase_staff_jwt(rotated_tok, jwk_client=jwk_rotated)["sub"] == sub


def test_rbac_permission_matrix_and_scope_isolation() -> None:
    """Verify receptionist vs supervisor permission separation, clinic isolation, and SLA deadlines."""
    assert "view_analytics" not in RECEPTIONIST_PERMISSIONS
    assert "reassign_handoff" not in RECEPTIONIST_PERMISSIONS
    assert "view_audit_history" not in RECEPTIONIST_PERMISSIONS
    assert "manage_staff_status" not in RECEPTIONIST_PERMISSIONS

    assert "view_analytics" in SUPERVISOR_PERMISSIONS
    assert "reassign_handoff" in SUPERVISOR_PERMISSIONS
    assert "view_audit_history" in SUPERVISOR_PERMISSIONS

    c1, c2 = uuid4(), uuid4()
    recp = StaffPrincipal(
        user_id=uuid4(),
        email="recp@careloop.local",
        full_name="Recp One",
        role="receptionist",
        is_active=True,
        clinic_id=c1,
        allowed_queues=("Reception",),
        permissions=RECEPTIONIST_PERMISSIONS,
        scope_mode="single_clinic",
    )
    enforce_clinic_scope(recp, c1)
    with pytest.raises(HTTPException) as exc_c:
        enforce_clinic_scope(recp, c2)
    assert exc_c.value.status_code == 403

    enforce_queue_scope(recp, "Reception")
    with pytest.raises(HTTPException) as exc_q:
        enforce_queue_scope(recp, "Emergency assistance")
    assert exc_q.value.status_code == 403

    # Dual SLA deadline anchoring
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    ack_due, res_due = compute_sla_deadlines("stat", t0)
    assert ack_due < res_due
    ack_over, res_over = compute_sla_flags(
        {"status": "open", "ack_sla_due_at": ack_due, "resolution_sla_due_at": res_due, "sla_due_at": res_due},
        now_utc=ack_due + timedelta(seconds=1),
    )
    assert ack_over is True and res_over is False
