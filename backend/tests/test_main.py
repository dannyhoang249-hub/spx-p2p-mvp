import os

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import app

client = TestClient(app)

VENDORS = [
    {
        "name": "Vendor A",
        "distance_km": 35,
        "price_note": "10% cheaper",
        "sla": "3-4 days",
    },
    {
        "name": "Vendor B",
        "distance_km": 2.5,
        "price_note": "estimated floor price",
        "sla": "within 2 hours",
    },
]


def payload(value: int = 5_000_000) -> dict:
    return {
        "request_name": "Repair sorting scanner",
        "estimated_value_vnd": value,
        "criticality": "Operational",
        "vendors": VENDORS,
    }


def test_health_does_not_expose_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    response = client.get("/api/health")

    assert response.status_code == 200
    assert "test-secret" not in response.text
    assert response.json()["status"] == "ok"


def test_tier_one_uses_rule_engine_without_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    response = client.post("/api/ai/vendor-recommendation", json=payload())

    assert response.status_code == 200
    assert response.json()["tier"] == "TIER_1"
    assert response.json()["provider"] == "rule-engine"
    assert response.json()["recommendation"] == "Vendor B"
    assert response.json()["requires_human_review"] is False


def test_tier_one_workflow_auto_approves_and_creates_po() -> None:
    created = client.post(
        "/api/workflows",
        json={
            "request_name": "Auto approve catalog item",
            "estimated_value_vnd": 5_000_000,
            "supplier": "Catalog Supplier",
            "quantity": 1,
            "unit_price_vnd": 5_000_000,
            "requester": "Hub Operations",
        },
    )

    assert created.status_code == 201
    workflow = created.json()
    assert workflow["status"] == "PO_RELEASED"
    assert workflow["po_number"].startswith("PO-")
    assert any("auto-approved" in event for event in workflow["events"])
    assert any("PO created automatically" in event for event in workflow["events"])


def test_tier_two_requires_provider_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    response = client.post(
        "/api/ai/vendor-recommendation",
        json=payload(50_000_000),
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "AI provider is not configured. Set LLM_API_KEY on the server."


def test_simulation_supports_tier_two_without_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    response = client.post(
        "/api/ai/vendor-recommendation/simulate",
        json=payload(50_000_000),
    )

    assert response.status_code == 200
    assert response.json()["tier"] == "TIER_2"
    assert response.json()["provider"] == "simulation"
    assert response.json()["recommendation"] == "Vendor B"
    assert response.json()["requires_human_review"] is True


def test_simulation_supports_tier_three_and_keeps_review_boundary() -> None:
    response = client.post(
        "/api/ai/vendor-recommendation/simulate",
        json=payload(150_000_000),
    )

    assert response.status_code == 200
    assert response.json()["tier"] == "TIER_3"
    assert response.json()["requires_human_review"] is True


def test_invalid_request_is_rejected() -> None:
    invalid = payload()
    invalid["vendors"] = [VENDORS[0]]

    response = client.post("/api/ai/vendor-recommendation", json=invalid)

    assert response.status_code == 422


def test_public_config_contains_only_safe_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "test-secret"
    monkeypatch.setenv("LLM_API_KEY", secret)

    response = client.get("/api/config")

    assert response.status_code == 200
    assert response.json() == {
        "service": "spx-p2p-ai",
        "ai_enabled": True,
        "api_version": "v1",
    }
    assert secret not in response.text


def test_duplicate_vendor_names_are_rejected() -> None:
    invalid = payload()
    invalid["vendors"] = [VENDORS[0], {**VENDORS[1], "name": " vendor   a "}]

    response = client.post("/api/ai/vendor-recommendation", json=invalid)

    assert response.status_code == 422


def test_blank_vendor_text_is_rejected() -> None:
    invalid = payload()
    invalid["vendors"] = [{**VENDORS[0], "name": "   "}, VENDORS[1]]

    response = client.post("/api/ai/vendor-recommendation", json=invalid)

    assert response.status_code == 422


def test_provider_non_object_json_returns_502(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "[]",
                        }
                    }
                ]
            }

    class FakeClient:
        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kwargs: FakeClient())

    response = client.post(
        "/api/ai/vendor-recommendation",
        json=payload(50_000_000),
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "AI provider returned invalid JSON"


def test_provider_invalid_vendor_returns_502(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"recommendation":"Unknown","rationale":"bad","confidence":0.9}',
                        }
                    }
                ]
            }

    class FakeClient:
        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kwargs: FakeClient())

    response = client.post(
        "/api/ai/vendor-recommendation",
        json=payload(50_000_000),
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "AI returned an invalid vendor"


def workflow_payload() -> dict:
    return {
        "request_name": "Replace conveyor sensor",
        "estimated_value_vnd": 12_000_000,
        "supplier": "Reliable Industrial",
        "quantity": 3,
        "unit_price_vnd": 4_000_000,
        "criticality": "Operational",
        "requester": "Hub Operations",
    }


def test_blank_workflow_supplier_is_rejected() -> None:
    invalid = {**workflow_payload(), "supplier": "   "}

    response = client.post("/api/workflows", json=invalid)

    assert response.status_code == 422


def test_workflow_happy_path_enforces_three_way_match() -> None:
    created = client.post("/api/workflows", json=workflow_payload())
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    assert created.json()["status"] == "PENDING_APPROVAL"

    assert client.post(
        f"/api/workflows/{workflow_id}/po",
        json={"actor": "Procurement"},
    ).status_code == 409

    approved = client.post(
        f"/api/workflows/{workflow_id}/approve",
        json={"actor": "Budget Owner", "reason": "Budget and supplier checks passed"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    po = client.post(
        f"/api/workflows/{workflow_id}/po",
        json={"actor": "Procurement"},
    )
    assert po.status_code == 200
    assert po.json()["status"] == "PO_RELEASED"
    assert po.json()["po_number"].startswith("PO-")

    receipt = client.post(
        f"/api/workflows/{workflow_id}/receipt",
        json={"actor": "Receiving", "quantity_received": 3},
    )
    assert receipt.status_code == 200
    assert receipt.json()["status"] == "RECEIVED"
    assert receipt.json()["grn_number"].startswith("GRN-")

    invoice = client.post(
        f"/api/workflows/{workflow_id}/invoice",
        json={
            "actor": "Accounts Payable",
            "invoice_number": " INV-1001 ",
            "quantity": 3,
            "amount_vnd": 12_000_000,
        },
    )
    assert invoice.status_code == 200
    assert invoice.json()["status"] == "MATCHED"
    assert invoice.json()["match_status"] == "MATCHED"
    assert invoice.json()["invoice_number"] == "INV-1001"

    paid = client.post(
        f"/api/workflows/{workflow_id}/finance-approve",
        json={"actor": "Finance"},
    )
    assert paid.status_code == 200
    assert paid.json()["status"] == "PAYMENT_APPROVED"
    assert len(paid.json()["events"]) == 6


def test_workflow_exception_cannot_be_finance_approved() -> None:
    created = client.post("/api/workflows", json=workflow_payload())
    workflow_id = created.json()["id"]

    client.post(f"/api/workflows/{workflow_id}/approve", json={"actor": "Budget Owner"})
    client.post(f"/api/workflows/{workflow_id}/po", json={"actor": "Procurement"})
    client.post(
        f"/api/workflows/{workflow_id}/receipt",
        json={"actor": "Receiving", "quantity_received": 3},
    )

    invoice = client.post(
        f"/api/workflows/{workflow_id}/invoice",
        json={
            "actor": "Accounts Payable",
            "invoice_number": "INV-1002",
            "quantity": 2,
            "amount_vnd": 11_000_000,
        },
    )
    assert invoice.status_code == 200
    assert invoice.json()["status"] == "RECEIVED"
    assert invoice.json()["match_status"] == "EXCEPTION"
    assert len(invoice.json()["match_reasons"]) == 2

    finance = client.post(
        f"/api/workflows/{workflow_id}/finance-approve",
        json={"actor": "Finance"},
    )
    assert finance.status_code == 409


def test_workflow_requires_full_receipt() -> None:
    created = client.post("/api/workflows", json=workflow_payload())
    workflow_id = created.json()["id"]
    client.post(f"/api/workflows/{workflow_id}/approve", json={"actor": "Budget Owner"})
    client.post(f"/api/workflows/{workflow_id}/po", json={"actor": "Procurement"})

    receipt = client.post(
        f"/api/workflows/{workflow_id}/receipt",
        json={"actor": "Receiving", "quantity_received": 2},
    )
    assert receipt.status_code == 422
