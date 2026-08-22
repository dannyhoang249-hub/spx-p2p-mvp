from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

WorkflowStatus = Literal["PENDING_APPROVAL", "APPROVED", "PO_RELEASED", "RECEIVED", "MATCHED", "PAYMENT_APPROVED", "REJECTED"]


class WorkflowCreateRequest(BaseModel):
    request_name: str = Field(min_length=3, max_length=240)
    estimated_value_vnd: int = Field(ge=1)
    supplier: str = Field(min_length=1, max_length=120)
    quantity: int = Field(default=1, ge=1)
    unit_price_vnd: int = Field(ge=1)
    criticality: Literal["Routine", "Operational"] = "Routine"
    requester: str = Field(default="Demo requester", min_length=1, max_length=120)


class DecisionRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=500)


class ReceiptRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    quantity_received: int = Field(ge=0)


class InvoiceRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    invoice_number: str = Field(min_length=1, max_length=80)
    quantity: int = Field(ge=0)
    amount_vnd: int = Field(ge=0)


class WorkflowRecord(BaseModel):
    id: str
    request_name: str
    estimated_value_vnd: int
    supplier: str
    quantity: int
    unit_price_vnd: int
    criticality: Literal["Routine", "Operational"]
    requester: str
    status: WorkflowStatus
    po_number: str | None = None
    grn_number: str | None = None
    invoice_number: str | None = None
    invoice_quantity: int | None = None
    invoice_amount_vnd: int | None = None
    match_status: Literal["NOT_CHECKED", "MATCHED", "EXCEPTION"] = "NOT_CHECKED"
    match_reasons: list[str] = Field(default_factory=list)
    events: list[str] = Field(default_factory=list)
    created_at: str


_workflows: dict[str, WorkflowRecord] = {}


def _get(workflow_id: str) -> WorkflowRecord:
    workflow = _workflows.get(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


def _require(workflow: WorkflowRecord, *statuses: WorkflowStatus) -> None:
    if workflow.status not in statuses:
        raise HTTPException(status_code=409, detail=f"Invalid transition from {workflow.status}")


def _event(workflow: WorkflowRecord, actor: str, action: str) -> None:
    workflow.events.append(f"{datetime.now(timezone.utc).isoformat()} · {actor} · {action}")


def create(request: WorkflowCreateRequest) -> WorkflowRecord:
    workflow = WorkflowRecord(
        id=f"PR-{uuid4().hex[:8].upper()}",
        request_name=" ".join(request.request_name.split()),
        estimated_value_vnd=request.estimated_value_vnd,
        supplier=" ".join(request.supplier.split()),
        quantity=request.quantity,
        unit_price_vnd=request.unit_price_vnd,
        criticality=request.criticality,
        requester=request.requester,
        status="PENDING_APPROVAL",
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    _event(workflow, request.requester, "Purchase request submitted")
    _workflows[workflow.id] = workflow
    return workflow


def all_workflows() -> list[WorkflowRecord]:
    return list(_workflows.values())


def get(workflow_id: str) -> WorkflowRecord:
    return _get(workflow_id)


def approve(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "PENDING_APPROVAL")
    workflow.status = "APPROVED"
    _event(workflow, request.actor, f"PR approved: {request.reason or 'budget and commercial checks passed'}")
    return workflow


def release_po(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "APPROVED")
    workflow.po_number = f"PO-{uuid4().hex[:8].upper()}"
    workflow.status = "PO_RELEASED"
    _event(workflow, request.actor, f"PO released: {workflow.po_number}")
    return workflow


def receive(workflow_id: str, request: ReceiptRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "PO_RELEASED")
    if request.quantity_received != workflow.quantity:
        raise HTTPException(status_code=422, detail="Full quantity receipt is required for this MVP")
    workflow.grn_number = f"GRN-{uuid4().hex[:8].upper()}"
    workflow.status = "RECEIVED"
    _event(workflow, request.actor, f"Goods receipt recorded: {workflow.grn_number}")
    return workflow


def invoice(workflow_id: str, request: InvoiceRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "RECEIVED")
    workflow.invoice_number = " ".join(request.invoice_number.split())
    workflow.invoice_quantity = request.quantity
    workflow.invoice_amount_vnd = request.amount_vnd
    expected_amount = workflow.quantity * workflow.unit_price_vnd
    reasons: list[str] = []
    if request.quantity != workflow.quantity:
        reasons.append("Invoice quantity does not match PO quantity")
    if request.amount_vnd != expected_amount:
        reasons.append(f"Invoice amount {request.amount_vnd} differs from PO amount {expected_amount}")
    workflow.match_reasons = reasons
    workflow.match_status = "MATCHED" if not reasons else "EXCEPTION"
    workflow.status = "MATCHED" if not reasons else "RECEIVED"
    _event(workflow, request.actor, "3-way match passed" if not reasons else "3-way match exception")
    return workflow


def finance_approve(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "MATCHED")
    workflow.status = "PAYMENT_APPROVED"
    _event(workflow, request.actor, f"Invoice approved for payment: {request.reason or 'match passed'}")
    return workflow


def reject(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _get(workflow_id)
    _require(workflow, "PENDING_APPROVAL", "RECEIVED", "MATCHED")
    workflow.status = "REJECTED"
    _event(workflow, request.actor, f"Workflow rejected: {request.reason or 'review required'}")
    return workflow