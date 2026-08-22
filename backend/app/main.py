from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator, model_validator

from .database import (
    add_audit_entry,
    get_workflow as db_get_workflow,
    init_db,
    list_audit_log as db_list_audit_log,
    list_test_cases as db_list_test_cases,
    list_workflows as db_list_workflows,
    get_llm_summary_cache,
    save_llm_summary,
    save_workflow,
    update_test_case as db_update_test_case,
)

app = FastAPI(title="SPX P2P AI Proxy", version="1.0.0")


@app.on_event("startup")
async def startup() -> None:
    init_db()

cors_origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)

Criticality = Literal["Routine", "Operational"]
Tier = Literal["TIER_1", "TIER_2", "TIER_3"]


class Vendor(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    distance_km: float = Field(ge=0, le=100_000)
    price_note: str = Field(min_length=1, max_length=240)
    sla: str = Field(min_length=1, max_length=120)

    @field_validator("name", "price_note", "sla")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized


class RecommendationRequest(BaseModel):
    request_name: str = Field(min_length=3, max_length=240)
    estimated_value_vnd: int = Field(ge=1, le=10_000_000_000)
    criticality: Criticality = "Routine"
    vendors: list[Vendor] = Field(min_length=2, max_length=10)

    @field_validator("request_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("request_name must not be blank")
        return normalized

    @model_validator(mode="after")
    def validate_unique_vendors(self) -> "RecommendationRequest":
        names = [vendor.name.casefold() for vendor in self.vendors]
        if len(names) != len(set(names)):
            raise ValueError("vendor names must be unique")
        return self


class RecommendationResponse(BaseModel):
    tier: Tier
    requires_human_review: bool
    recommendation: str
    rationale: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0, le=1)
    provider: str = Field(min_length=1, max_length=80)


def tier_for(value_vnd: int) -> Tier:
    if value_vnd < 10_000_000:
        return "TIER_1"
    if value_vnd <= 100_000_000:
        return "TIER_2"
    return "TIER_3"


def choose_vendor(request: RecommendationRequest) -> Vendor:
    return min(
        request.vendors,
        key=lambda item: (
            0 if request.criticality == "Operational" else 1,
            item.distance_km,
            item.name.casefold(),
        ),
    )


def deterministic_recommendation(request: RecommendationRequest) -> RecommendationResponse:
    vendor = choose_vendor(request)
    return RecommendationResponse(
        tier="TIER_1",
        requires_human_review=False,
        recommendation=vendor.name,
        rationale=(
            "Tier 1 request: deterministic routing selected the nearest available vendor. "
            "Requests under 10M VND are auto-approved when deterministic policy checks pass."
        ),
        confidence=0.99,
        provider="rule-engine",
    )


def simulated_recommendation(request: RecommendationRequest) -> RecommendationResponse:
    vendor = choose_vendor(request)
    tier = tier_for(request.estimated_value_vnd)
    return RecommendationResponse(
        tier=tier,
        requires_human_review=tier != "TIER_1",
        recommendation=vendor.name,
        rationale=(
            "Simulation mode: deterministic recommendation generated without an external AI "
            "provider. Tier 1 requests under 10M VND are auto-approved; Tier 2/3 require human approval."
        ),
        confidence=0.86,
        provider="simulation",
    )


def provider_settings() -> tuple[str, str, str]:
    return (
        os.getenv("LLM_API_KEY", "").strip(),
        os.getenv("LLM_BASE_URL", "https://llm.porfolio.info.vn/v1").rstrip("/"),
        os.getenv("LLM_MODEL", "claude-sonnet-5").strip(),
    )


def _provider_error() -> HTTPException:
    return HTTPException(status_code=502, detail="AI provider request failed")


async def call_llm(request: RecommendationRequest) -> RecommendationResponse:
    api_key, base_url, model = provider_settings()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="AI provider is not configured. Set LLM_API_KEY on the server.",
        )

    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a procurement recommendation assistant. Return JSON only with "
                    "recommendation (exact vendor name), rationale (under 500 chars), and "
                    "confidence (number 0 to 1). Recommend, never approve. Prioritize SLA and "
                    "distance for Operational requests, then price. Do not invent facts."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "request_name": request.request_name,
                        "estimated_value_vnd": request.estimated_value_vnd,
                        "criticality": request.criticality,
                        "vendors": [vendor.model_dump() for vendor in request.vendors],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }

    try:
        timeout = httpx.Timeout(20.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            raw_content = response.json()["choices"][0]["message"]["content"]
            parsed = json.loads(raw_content)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise _provider_error() from exc

    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="AI provider returned invalid JSON")

    recommendation = parsed.get("recommendation")
    rationale = parsed.get("rationale")
    valid_names = {vendor.name for vendor in request.vendors}
    if not isinstance(recommendation, str) or recommendation.strip() not in valid_names:
        raise HTTPException(status_code=502, detail="AI returned an invalid vendor")
    if not isinstance(rationale, str) or not rationale.strip():
        rationale = "Human review required."
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    if not math.isfinite(confidence):
        confidence = 0.0

    return RecommendationResponse(
        tier=tier_for(request.estimated_value_vnd),
        requires_human_review=True,
        recommendation=recommendation.strip(),
        rationale=rationale.strip()[:500],
        confidence=max(0.0, min(1.0, confidence)),
        provider="litellm-claude-sonnet-5",
    )


DetailState = Literal["PASSED", "ACTIVE", "WAITING", "NOT_IMPLEMENTED"]

DETAIL_STAGES = [
    ("intake", "1. Request Intake", "Ghi nhận nhu cầu, giá trị, mức độ khẩn cấp và thông tin nhà cung cấp", "implemented"),
    ("policy", "2. Policy & Budget Check", "Kiểm tra dữ liệu bắt buộc, chính sách mua sắm và cấp phê duyệt", "implemented"),
    ("sourcing", "3. Sourcing / RFQ", "Thu thập và so sánh báo giá từ các nhà cung cấp", "implemented"),
    ("evaluation", "4. AI Vendor Evaluation", "Xếp hạng nhà cung cấp theo SLA, khoảng cách, giá và bằng chứng", "implemented"),
    ("approval", "5. Human Approval Gate", "Người có thẩm quyền kiểm tra bằng chứng và quyết định phê duyệt", "implemented"),
    ("po", "6. PO Generation", "Tạo và phát hành đơn đặt hàng cho nhà cung cấp được duyệt", "implemented"),
    ("receipt", "7. Goods / Service Receipt", "Xác nhận đã nhận đủ hàng hóa hoặc hoàn tất dịch vụ", "implemented"),
    ("matching", "8. Invoice 3-Way Matching", "Đối chiếu PO, biên bản nhận hàng/dịch vụ và hóa đơn", "implemented"),
    ("finance", "9. Finance Exception Review", "Kế toán xử lý sai lệch trước khi cho phép thanh toán", "implemented"),
    ("payment", "10. Payment Settlement / ERP Posting", "Phê duyệt thanh toán và ghi nhận giao dịch lên ERP", "not_implemented"),
    ("path_a", "AI Path A — Rule Engine", "Định tuyến tự động cho mặt hàng chuẩn hóa và giá trị thấp", "implemented"),
    ("path_b", "AI Path B — SLM/OCR nội bộ", "Đọc dữ liệu hóa đơn hoặc tài liệu để giảm nhập liệu thủ công", "not_implemented"),
    ("path_c", "AI Path C — Semantic Cache", "Trả lời nhanh các câu hỏi chính sách hoặc SKU lặp lại", "not_implemented"),
    ("path_d", "AI Path D — Heavy LLM + Human Gate", "Phân tích hồ sơ phức tạp nhưng vẫn bắt buộc người phê duyệt", "not_implemented"),
]


def _detail_stage_description(
    stage_id: str,
    default: str,
    workflow: dict[str, Any] | None,
    case: dict[str, Any] | None,
) -> str:
    request_name = (workflow or {}).get("request_name") or (case or {}).get("scenario") or "nhu cầu vận hành"
    supplier = (workflow or {}).get("supplier") or "vendor được lựa chọn"
    quantity = (workflow or {}).get("quantity")

    if stage_id == "intake":
        if quantity:
            return f"Đã yêu cầu mua {quantity} đơn vị cho nhu cầu “{request_name}”."
        return f"Đã ghi nhận yêu cầu mua sắm cho nhu cầu “{request_name}”."
    if stage_id == "policy":
        return "Đã kiểm tra các trường bắt buộc, giá trị đơn hàng và cấp phê duyệt theo chính sách."
    if stage_id == "sourcing":
        if workflow:
            return (
                f"Đã thu thập và so sánh báo giá. "
                f"Hệ thống đề xuất {supplier} để người phụ trách xem xét."
            )
        return "Đã thu thập và ghi nhận kết quả báo giá từ các nhà cung cấp."
    if stage_id == "evaluation":
        if workflow:
            return f"Đã đánh giá các lựa chọn và đề xuất {supplier} dựa trên SLA, khoảng cách và giá."
        return "Đang chờ hệ thống đánh giá các lựa chọn nhà cung cấp từ dữ liệu báo giá."
    if stage_id == "approval":
        if workflow and (workflow.get("status") in {"APPROVED", "PO_RELEASED", "RECEIVED", "MATCHED", "PAYMENT_APPROVED"}):
            return f"Đã được người có thẩm quyền phê duyệt để tiếp tục đặt hàng với {supplier}."
        return "Đang chờ người phụ trách kiểm tra bằng chứng, rủi ro nhà cung cấp và cấp phê duyệt."
    if stage_id == "po":
        if workflow:
            return f"Đã tạo PO cho {supplier} theo nhu cầu “{request_name}”."
        return "Đã tạo PO cho vendor được phê duyệt theo nhu cầu mua sắm."
    if stage_id == "receipt":
        return "Đã ghi nhận việc nhận hàng hoặc hoàn tất dịch vụ theo PO."
    if stage_id == "matching":
        return "Đã đối chiếu PO, biên bản nhận hàng/dịch vụ và hóa đơn để kiểm tra sai lệch."
    if stage_id == "finance":
        if workflow and workflow.get("match_status") == "EXCEPTION":
            return "Đang chờ Kế toán xử lý sai lệch trước khi cho phép thanh toán."
        return "Kế toán kiểm tra kết quả đối chiếu và chuẩn bị quyết định thanh toán."
    if stage_id == "payment":
        return "Chưa thực hiện; cần hoàn tất phê duyệt thanh toán và ghi nhận giao dịch lên ERP."
    if stage_id == "path_a":
        return "Hệ thống kiểm tra quy tắc mua hàng chuẩn hóa và tự động phê duyệt đơn dưới 10 triệu khi đủ điều kiện."
    if stage_id == "path_b":
        return "Chưa thực hiện; dự kiến đọc thông tin từ hóa đơn hoặc tài liệu để giảm nhập liệu thủ công."
    if stage_id == "path_c":
        return "Chưa thực hiện; dự kiến trả lời nhanh các câu hỏi chính sách hoặc SKU đã gặp trước đó."
    if stage_id == "path_d":
        return "Chưa thực hiện; dự kiến hỗ trợ các hồ sơ phức tạp hoặc có giá trị cao, nhưng vẫn cần người phê duyệt."
    return default

AI_PATH_DEFINITIONS = {
    "A": {
        "name": "Path A · Rule Engine",
        "trigger": "Mặt hàng chuẩn hóa, có trong e-Catalog và giá trị dưới 10 triệu VND.",
        "business_action": "Hệ thống kiểm tra quy tắc cố định, tự động phê duyệt đơn dưới 10 triệu khi đủ điều kiện và tạo PO.",
        "mvp": "Đã có mô phỏng định tuyến Tier 1; kiểm tra e-Catalog và hạn mức 30 ngày vẫn cần hoàn thiện.",
        "state": "implemented",
    },
    "B": {
        "name": "Path B · SLM/OCR nội bộ",
        "trigger": "Có ảnh hóa đơn hoặc tài liệu cần đọc các trường dữ liệu chuẩn.",
        "business_action": "Đọc mã số thuế, tổng tiền, SKU và ngày hóa đơn để giảm nhập liệu thủ công; trường không chắc chắn sẽ chuyển người kiểm tra.",
        "mvp": "Chưa phát triển trong MVP. Nếu kích hoạt, case TC-P2P-005 sẽ đi nhánh này trước bước đối chiếu hóa đơn.",
        "state": "not_implemented",
    },
    "C": {
        "name": "Path C · Semantic Cache",
        "trigger": "Câu hỏi chính sách/SKU lặp lại có độ tương đồng từ 0.92 trở lên.",
        "business_action": "Trả lời ngay từ kho câu trả lời đã kiểm duyệt, thường dưới một giây, không tốn lượt gọi LLM.",
        "mvp": "Chưa phát triển trong MVP. TC-P2P-006 sẽ kết thúc ở nhánh cache nếu tìm thấy câu trả lời đủ tin cậy.",
        "state": "not_implemented",
    },
    "D": {
        "name": "Path D · Heavy LLM + Human Gate",
        "trigger": "Hợp đồng phức tạp hoặc giao dịch trên 100 triệu VND cần phân tích ngữ nghĩa.",
        "business_action": "LLM chỉ lập bản dự thảo rủi ro (ví dụ điều khoản phạt SLA); CFO và Ban Giám đốc vẫn phải ký, AI không được tự phê duyệt.",
        "mvp": "Chưa phát triển trong MVP. TC-P2P-007 sẽ đi qua phân tích hợp đồng rồi dừng tại cổng ký duyệt bắt buộc.",
        "state": "not_implemented",
    },
}

CASE_BUSINESS_EXPLANATIONS = {
    "TC-P2P-001": "Hub báo thiết bị hỏng đang ảnh hưởng vận hành. Hệ thống ưu tiên yêu cầu này để cấp duyệt xử lý trước, bảo vệ SLA giao nhận.",
    "TC-P2P-002": "Đây là đơn mua nhỏ, hàng chuẩn và giá đã biết. Hệ thống tự động phê duyệt để nhân viên không phải chờ phê duyệt thủ công.",
    "TC-P2P-003": "Hai đơn nhỏ cùng nhà cung cấp thực chất có thể là một đơn bị tách. Hệ thống phải cộng dồn chi tiêu 30 ngày và chuyển người phụ trách kiểm tra.",
    "TC-P2P-004": "Đơn 50 triệu cần so sánh đủ ba báo giá. Khi mới có một báo giá, hệ thống dừng lại để người yêu cầu bổ sung bằng chứng mua sắm.",
    "TC-P2P-005": "Nhân viên không cần gõ lại hóa đơn chụp từ điện thoại. OCR sẽ đọc dữ liệu, nhưng thông tin không chắc chắn phải được người kiểm tra trước khi thanh toán.",
    "TC-P2P-006": "Câu hỏi chính sách đã có câu trả lời được kiểm duyệt. Cache giúp nhân viên nhận câu trả lời nhanh mà không phát sinh chi phí gọi mô hình lớn.",
    "TC-P2P-007": "Hợp đồng 150 triệu có rủi ro pháp lý và điều khoản SLA. AI chỉ hỗ trợ đọc và tóm tắt rủi ro; quyền cam kết vẫn thuộc CFO và Ban Giám đốc.",
    "TC-P2P-008": "PO, hàng đã nhận đủ và hóa đơn khớp nhau. Kế toán có thể cho thanh toán vì ba nguồn bằng chứng nhất quán.",
    "TC-P2P-009": "Hóa đơn cao hơn giá đã đặt. Hệ thống khóa thanh toán và chuyển Kế toán xử lý, tránh trả sai tiền cho nhà cung cấp.",
    "TC-P2P-010": "Người ở Hub A không được xem hoặc duyệt dữ liệu của Hub B. Việc từ chối và ghi log giúp bảo vệ dữ liệu và truy vết sự cố.",
}


def _ai_path_tree(case: dict[str, Any] | None) -> list[dict[str, Any]]:
    code = case["code"] if case else None
    selected = {
        "TC-P2P-002": "A",
        "TC-P2P-005": "B",
        "TC-P2P-006": "C",
        "TC-P2P-007": "D",
    }.get(code)
    nodes = []
    for key, path in AI_PATH_DEFINITIONS.items():
        nodes.append({
            "id": f"path_{key.lower()}",
            "label": path["name"],
            "trigger": path["trigger"],
            "business_action": path["business_action"],
            "mvp_note": path["mvp"],
            "state": "ACTIVE" if selected == key else ("NOT_IMPLEMENTED" if path["state"] == "not_implemented" else "WAITING"),
            "selected": selected == key,
        })
    return nodes


def _detail_stage_state(
    stage: str,
    workflow: dict[str, Any] | None,
    case: dict[str, Any] | None,
) -> DetailState:
    if stage in {"payment", "path_b", "path_c", "path_d"}:
        return "NOT_IMPLEMENTED"
    if stage == "path_a":
        return "PASSED" if case and case["code"] == "TC-P2P-002" else "WAITING"
    if not workflow:
        return "WAITING"
    status = workflow.get("status")
    if stage in {"intake", "policy", "sourcing"}:
        return "PASSED"
    if stage == "evaluation":
        return "PASSED" if status in {"PENDING_APPROVAL", "APPROVED", "PO_RELEASED", "RECEIVED", "MATCHED", "PAYMENT_APPROVED"} else "ACTIVE"
    if stage == "approval":
        return "PASSED" if status in {"APPROVED", "PO_RELEASED", "RECEIVED", "MATCHED", "PAYMENT_APPROVED"} else "ACTIVE"
    if stage == "po":
        return "PASSED" if status in {"PO_RELEASED", "RECEIVED", "MATCHED", "PAYMENT_APPROVED"} else "ACTIVE"
    if stage == "receipt":
        return "PASSED" if status in {"RECEIVED", "MATCHED", "PAYMENT_APPROVED"} else "ACTIVE"
    if stage == "matching":
        if workflow.get("match_status") == "MATCHED":
            return "PASSED"
        if workflow.get("match_status") == "EXCEPTION":
            return "WAITING"
        return "ACTIVE" if status == "RECEIVED" else "WAITING"
    if stage == "finance":
        if status == "PAYMENT_APPROVED":
            return "PASSED"
        if workflow.get("match_status") == "MATCHED":
            return "ACTIVE"
        return "WAITING"
    return "WAITING"


def _detail_explanation(case: dict[str, Any] | None, workflow: dict[str, Any] | None) -> str:
    if not case:
        return "Yêu cầu mới đã được ghi nhận. Người phụ trách tiếp tục các bước còn lại theo trạng thái workflow."
    business = CASE_BUSINESS_EXPLANATIONS.get(case["code"], case["scenario"])
    workflow_state = workflow.get("status") if workflow else "chưa có workflow"
    return (
        f"{business} Hiện trạng: {case.get('status', 'NOT_STARTED').lower()}, "
        f"workflow {workflow_state.lower()}. "
        "Các bước màu xám là phần thiết kế đã biết nhưng MVP chưa xây dựng."
    )


def _build_detail_report() -> list[dict[str, Any]]:
    cases = db_list_test_cases()
    workflows = db_list_workflows()
    by_code = {item.get("test_case_code"): item for item in workflows if item.get("test_case_code")}
    reports: list[dict[str, Any]] = []

    for case in cases:
        workflow = by_code.get(case["code"])
        reports.append({
            "key": case["code"],
            "kind": "seeded_test_case",
            "module": case["module"],
            "scenario": case["scenario"],
            "inputs": case["inputs"],
            "expected_result": case["expected_result"],
            "priority": case["priority"],
            "status": case["status"],
            "workflow_id": case["workflow_id"],
            "workflow_status": workflow.get("status") if workflow else None,
            "explanation": _detail_explanation(case, workflow),
            "business_explanation": CASE_BUSINESS_EXPLANATIONS.get(case["code"], case["scenario"]),
            "ai_paths": _ai_path_tree(case),
            "stages": [
                {
                    "id": stage_id,
                    "name": name,
                    "description": _detail_stage_description(stage_id, description, workflow, case),
                    "state": _detail_stage_state(stage_id, workflow, case),
                }
                for stage_id, name, description, _ in DETAIL_STAGES
            ],
        })

    linked_ids = {item.get("id") for item in workflows if item.get("test_case_code")}
    for workflow in workflows:
        if workflow.get("id") in linked_ids:
            continue
        reports.append({
            "key": f"LIVE-{workflow['id']}",
            "kind": "live_input",
            "module": "Live request input",
            "scenario": workflow["request_name"],
            "inputs": workflow.get("justification", ""),
            "expected_result": "Complete the end-to-end P2P workflow with auditability.",
            "priority": "LIVE",
            "status": workflow.get("status", "PENDING_APPROVAL"),
            "workflow_id": workflow["id"],
            "workflow_status": workflow.get("status"),
            "explanation": _detail_explanation(None, workflow),
            "business_explanation": "Yêu cầu mới đang được theo dõi theo trạng thái thực tế của workflow; người dùng xem bước tiếp theo trong phần hành động.",
            "ai_paths": _ai_path_tree(None),
            "stages": [
                {
                    "id": stage_id,
                    "name": name,
                    "description": _detail_stage_description(stage_id, description, workflow, None),
                    "state": _detail_stage_state(stage_id, workflow, None),
                }
                for stage_id, name, description, _ in DETAIL_STAGES
            ],
        })
    return reports


class DetailSummaryRequest(BaseModel):
    keys: list[str] = Field(default_factory=list, max_length=50)


def _fallback_summary(report: dict[str, Any]) -> str:
    passed = sum(stage["state"] == "PASSED" for stage in report["stages"])
    waiting = [stage["name"] for stage in report["stages"] if stage["state"] == "WAITING"]
    planned = [stage["name"] for stage in report["stages"] if stage["state"] == "NOT_IMPLEMENTED"]
    next_step = waiting[0] if waiting else "tiếp tục theo dõi"
    return (
        f"{report['key']} đã đi qua {passed}/{len(report['stages'])} bước/capability. "
        f"Bước cần xử lý tiếp: {next_step}. "
        f"Chưa phát triển: {', '.join(planned) or 'không có'}."
    )


async def _summarize_reports(
    reports: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, Any]]:
    keys = [report["key"] for report in reports]
    cached = get_llm_summary_cache(keys)
    summaries = {key: item["summary"] for key, item in cached.items()}
    missing_reports = [report for report in reports if report["key"] not in cached]
    api_key, base_url, model = provider_settings()
    cache_info: dict[str, Any] = {
        "cached_keys": list(cached),
        "llm_keys_requested": [],
        "provider": "cache" if cached else "fallback",
    }

    if not missing_reports:
        return summaries, cache_info

    fallback = {report["key"]: _fallback_summary(report) for report in missing_reports}
    summaries.update(fallback)
    if not api_key:
        return summaries, cache_info

    cache_info["llm_keys_requested"] = [report["key"] for report in missing_reports]
    cache_info["provider"] = "llm"
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là chuyên gia P2P đang viết cho quản lý vận hành, không phải kỹ sư. "
                    "Trả về JSON object map key sang một đoạn tiếng Việt dưới 450 ký tự. "
                    "Dùng từ dễ hiểu, giải thích request đã đi qua bước nào, đang chờ ai, "
                    "nếu đi vào Path A/B/C/D thì hệ thống sẽ làm gì, và phần nào chưa có trong MVP. "
                    "Không dùng thuật ngữ kỹ thuật nếu không giải thích; không bịa dữ liệu."
                ),
            },
            {"role": "user", "content": json.dumps(missing_reports, ensure_ascii=False)},
        ],
    }
    try:
        timeout = httpx.Timeout(30.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                if key in fallback and isinstance(value, str) and value.strip():
                    summary = value.strip()[:450]
                    summaries[key] = summary
                    save_llm_summary(key, summary, "llm")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        pass
    return summaries, cache_info


@app.get("/api/detail-report")
async def detail_report() -> dict[str, Any]:
    reports = _build_detail_report()
    summaries, cache_info = await _summarize_reports(reports)
    for report in reports:
        report["summary"] = summaries[report["key"]]
    return {
        "source": "SPX_P2P_Digitization_EN (2).md + spx-p2p-ai-human-in-loop.drawio.xml",
        "summary_cache": cache_info,
        "legend": {
            "PASSED": "Đã đi qua",
            "ACTIVE": "Đang xử lý",
            "WAITING": "Chờ người hoặc dữ liệu",
            "NOT_IMPLEMENTED": "Chưa phát triển — hiển thị nền xám",
        },
        "reports": reports,
    }


@app.post("/api/detail-report/summarize")
async def summarize_detail_report(request: DetailSummaryRequest) -> dict[str, Any]:
    reports = _build_detail_report()
    if request.keys:
        selected = set(request.keys)
        reports = [report for report in reports if report["key"] in selected]
    summaries, cache_info = await _summarize_reports(reports)
    return {
        "summaries": summaries,
        "provider": cache_info["provider"],
        "summary_cache": cache_info,
    }


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "spx-p2p-backend"}


@app.get("/api/config")
async def public_config() -> dict[str, bool | str]:
    return {
        "service": "spx-p2p-ai",
        "ai_enabled": bool(provider_settings()[0]),
        "api_version": "v1",
    }


@app.post("/api/ai/vendor-recommendation", response_model=RecommendationResponse)
async def vendor_recommendation(request: RecommendationRequest) -> RecommendationResponse:
    if tier_for(request.estimated_value_vnd) == "TIER_1":
        return deterministic_recommendation(request)
    return await call_llm(request)


@app.post("/api/ai/vendor-recommendation/simulate", response_model=RecommendationResponse)
async def simulate_vendor_recommendation(request: RecommendationRequest) -> RecommendationResponse:
    return simulated_recommendation(request)


WorkflowStatus = Literal[
    "PENDING_APPROVAL",
    "APPROVED",
    "PO_RELEASED",
    "RECEIVED",
    "MATCHED",
    "PAYMENT_APPROVED",
    "REJECTED",
]


class WorkflowCreateRequest(BaseModel):
    request_name: str = Field(min_length=3, max_length=240)
    estimated_value_vnd: int = Field(ge=1, le=10_000_000_000)
    supplier: str = Field(min_length=1, max_length=120)
    quantity: int = Field(default=1, ge=1, le=1_000_000)
    unit_price_vnd: int = Field(ge=1, le=10_000_000_000)
    criticality: Criticality = "Routine"
    requester: str = Field(default="Demo requester", min_length=1, max_length=120)
    hub_id: str = Field(default="Hub Operations A", min_length=1, max_length=120)
    department_id: str = Field(default="Hub Operations", min_length=1, max_length=120)
    justification: str = Field(default="", max_length=1000)
    operational_blocking: bool = False
    test_case_code: str | None = Field(default=None, max_length=40)
    quotation_count: int = Field(default=2, ge=0, le=20)

    @field_validator("request_name", "supplier", "requester", "hub_id", "department_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized


class DecisionRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=500)


class ReceiptRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    quantity_received: int = Field(ge=0, le=1_000_000)


class InvoiceRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=120)
    invoice_number: str = Field(min_length=1, max_length=80)
    quantity: int = Field(ge=0, le=1_000_000)
    amount_vnd: int = Field(ge=0, le=10_000_000_000)


class WorkflowRecord(BaseModel):
    id: str
    request_name: str
    estimated_value_vnd: int
    supplier: str
    quantity: int
    unit_price_vnd: int
    criticality: Criticality
    requester: str
    hub_id: str = "Hub Operations A"
    department_id: str = "Hub Operations"
    justification: str = ""
    operational_blocking: bool = False
    test_case_code: str | None = None
    quotation_count: int = 2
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


def _workflow(workflow_id: str) -> WorkflowRecord:
    payload = db_get_workflow(workflow_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return WorkflowRecord.model_validate(payload)


def _persist(workflow: WorkflowRecord, actor: str, action: str) -> WorkflowRecord:
    save_workflow(workflow.model_dump())
    add_audit_entry(
        actor=actor,
        action=action,
        workflow_id=workflow.id,
        test_case_code=workflow.test_case_code,
    )
    if workflow.test_case_code:
        case_status = (
            "PASSED"
            if workflow.status in {"MATCHED", "PAYMENT_APPROVED"}
            else "FAILED"
            if workflow.status == "REJECTED"
            else "IN_PROGRESS"
        )
        db_update_test_case(
            workflow.test_case_code,
            status=case_status,
            workflow_id=workflow.id,
        )
    return workflow


def _require_status(workflow: WorkflowRecord, *allowed: WorkflowStatus) -> None:
    if workflow.status not in allowed:
        raise HTTPException(
            status_code=409,
            detail=f"Invalid transition from {workflow.status}; expected {' or '.join(allowed)}",
        )


def _event(workflow: WorkflowRecord, actor: str, action: str) -> None:
    workflow.events.append(f"{datetime.now(timezone.utc).isoformat()} · {actor} · {action}")


@app.post("/api/workflows", response_model=WorkflowRecord, status_code=201)
async def create_workflow(request: WorkflowCreateRequest) -> WorkflowRecord:
    workflow_id = f"PR-{uuid4().hex[:8].upper()}"
    workflow = WorkflowRecord(
        id=workflow_id,
        request_name=" ".join(request.request_name.split()),
        estimated_value_vnd=request.estimated_value_vnd,
        supplier=" ".join(request.supplier.split()),
        quantity=request.quantity,
        unit_price_vnd=request.unit_price_vnd,
        criticality=request.criticality,
        requester=request.requester,
        hub_id=request.hub_id,
        department_id=request.department_id,
        justification=request.justification,
        operational_blocking=request.operational_blocking,
        test_case_code=request.test_case_code,
        quotation_count=request.quotation_count,
        status="PENDING_APPROVAL",
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    _event(workflow, request.requester, "Purchase request submitted")
    saved = _persist(workflow, request.requester, "Purchase request submitted")
    if workflow.estimated_value_vnd < 10_000_000:
        workflow.status = "APPROVED"
        auto_approval_action = "PR auto-approved: Tier 1 value below 10M VND"
        _event(workflow, "Rule Engine", auto_approval_action)
        saved = _persist(workflow, "Rule Engine", auto_approval_action)

        workflow.po_number = f"PO-{uuid4().hex[:8].upper()}"
        workflow.status = "PO_RELEASED"
        po_action = f"PO created automatically: {workflow.po_number}"
        _event(workflow, "Rule Engine", po_action)
        saved = _persist(workflow, "Rule Engine", po_action)
    if workflow.test_case_code:
        db_update_test_case(workflow.test_case_code, "IN_PROGRESS", workflow.id)
    return saved


@app.get("/api/workflows", response_model=list[WorkflowRecord])
async def list_workflows() -> list[WorkflowRecord]:
    return [WorkflowRecord.model_validate(item) for item in db_list_workflows()]


@app.get("/api/audit-log")
async def list_audit_log() -> list[dict[str, object]]:
    return db_list_audit_log()


class TestCaseUpdateRequest(BaseModel):
    status: Literal["NOT_STARTED", "IN_PROGRESS", "PASSED", "FAILED", "BLOCKED"] | None = None
    workflow_id: str | None = None
    note: str | None = Field(default=None, max_length=500)


@app.get("/api/test-cases")
async def list_test_cases() -> list[dict[str, object]]:
    return db_list_test_cases()


@app.put("/api/test-cases/{code}")
async def update_test_case(code: str, request: TestCaseUpdateRequest) -> dict[str, object]:
    updated = db_update_test_case(
        code,
        status=request.status,
        workflow_id=request.workflow_id,
        note=request.note,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Test case not found")
    return updated


@app.get("/api/workflows/{workflow_id}", response_model=WorkflowRecord)
async def get_workflow(workflow_id: str) -> WorkflowRecord:
    return _workflow(workflow_id)


@app.post("/api/workflows/{workflow_id}/approve", response_model=WorkflowRecord)
async def approve_workflow(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "PENDING_APPROVAL")
    workflow.status = "APPROVED"
    action = f"PR approved: {request.reason or 'commercial and budget checks passed'}"
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)


@app.post("/api/workflows/{workflow_id}/po", response_model=WorkflowRecord)
async def release_po(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "APPROVED")
    workflow.po_number = f"PO-{uuid4().hex[:8].upper()}"
    workflow.status = "PO_RELEASED"
    action = f"PO released: {workflow.po_number}"
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)


@app.post("/api/workflows/{workflow_id}/receipt", response_model=WorkflowRecord)
async def record_receipt(workflow_id: str, request: ReceiptRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "PO_RELEASED")
    if request.quantity_received != workflow.quantity:
        raise HTTPException(status_code=422, detail="Full quantity receipt is required for this MVP")
    workflow.grn_number = f"GRN-{uuid4().hex[:8].upper()}"
    workflow.status = "RECEIVED"
    action = f"Goods receipt recorded: {workflow.grn_number}"
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)


@app.post("/api/workflows/{workflow_id}/invoice", response_model=WorkflowRecord)
async def submit_invoice(workflow_id: str, request: InvoiceRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "RECEIVED")
    workflow.invoice_number = " ".join(request.invoice_number.split())
    workflow.invoice_quantity = request.quantity
    workflow.invoice_amount_vnd = request.amount_vnd
    workflow.match_reasons = []
    if request.quantity != workflow.quantity:
        workflow.match_reasons.append("Invoice quantity does not match PO quantity")
    expected_amount = workflow.quantity * workflow.unit_price_vnd
    if request.amount_vnd != expected_amount:
        workflow.match_reasons.append(
            f"Invoice amount {request.amount_vnd} differs from PO amount {expected_amount}"
        )
    workflow.match_status = "MATCHED" if not workflow.match_reasons else "EXCEPTION"
    workflow.status = "MATCHED" if workflow.match_status == "MATCHED" else "RECEIVED"
    action = (
        "3-way match passed"
        if workflow.match_status == "MATCHED"
        else "3-way match exception"
    )
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)


@app.post("/api/workflows/{workflow_id}/finance-approve", response_model=WorkflowRecord)
async def finance_approve(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "MATCHED")
    workflow.status = "PAYMENT_APPROVED"
    action = f"Invoice approved for payment: {request.reason or 'match passed'}"
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)


@app.post("/api/workflows/{workflow_id}/reject", response_model=WorkflowRecord)
async def reject_workflow(workflow_id: str, request: DecisionRequest) -> WorkflowRecord:
    workflow = _workflow(workflow_id)
    _require_status(workflow, "PENDING_APPROVAL", "RECEIVED", "MATCHED")
    workflow.status = "REJECTED"
    action = f"Workflow rejected: {request.reason or 'review required'}"
    _event(workflow, request.actor, action)
    return _persist(workflow, request.actor, action)
