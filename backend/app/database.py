from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TestCaseStatus = str

# 10 test cases from p2p_mvp_test_cases.md, seeded once per database file.
TEST_CASES: list[tuple[str, str, str, str, str, str]] = [
    (
        "TC-P2P-001",
        "Khởi tạo yêu cầu (Intake)",
        'Xác thực gắn cờ khẩn cấp "Operational-blocking" để bảo vệ SLA vận hành tại Hub.',
        "Tạo PR cho thiết bị hỏng tại Hub (máy quét PDA, cân điện tử), chọn cờ Operational-blocking.",
        "PR chuyển sang ưu tiên cao nhất, thông báo ngay cho cấp duyệt và áp SLA phê duyệt khẩn cấp.",
        "P0",
    ),
    (
        "TC-P2P-002",
        "Phê duyệt Tier 1 (Path A - Rule Engine)",
        "Tự động phê duyệt (straight-through) cho mặt hàng e-Catalog dưới 10M VND.",
        "Nhân viên Hub tạo PR 8.5M VND cho vật tư tiêu hao có đơn giá trong e-Catalog.",
        "Rule Engine tự duyệt và sinh PO gửi NCC trong vòng dưới 5 phút, không cần duyệt thủ công.",
        "P0",
    ),
    (
        "TC-P2P-003",
        "Kiểm soát gian lận (Fraud Guard)",
        "Ngăn chia nhỏ đơn hàng (split orders) bằng hạn mức cuốn chiếu 30 ngày.",
        "Hai PR liên tiếp 7M và 6M VND cho cùng NCC trong 30 ngày (tổng > 10M).",
        "Chặn tự động duyệt PR thứ hai, bật cảnh báo gian lận và định tuyến duyệt thủ công.",
        "P0",
    ),
    (
        "TC-P2P-004",
        "Phê duyệt Tier 2",
        "Bắt buộc đối chiếu 3 báo giá (3-vendor RFQ) cho giá trị 10M - 100M VND.",
        "PR mua thiết bị 50M VND nhưng chỉ đính kèm 1 báo giá.",
        "Chặn gửi PR đi duyệt và yêu cầu tải lên tối thiểu 3 báo giá từ các NCC khác nhau.",
        "P1",
    ),
    (
        "TC-P2P-005",
        "Định tuyến AI Path B (SLM OCR)",
        "Trích xuất thông tin hóa đơn tự động từ ảnh chụp chất lượng trung bình.",
        "Tải lên hóa đơn NCC dạng ảnh chụp điện thoại hơi mờ hoặc nghiêng góc nhẹ.",
        "OCR nội bộ trích xuất đúng mã số thuế, tổng tiền, danh sách SKU và ngày hóa đơn.",
        "P1",
    ),
    (
        "TC-P2P-006",
        "Định tuyến AI Path C (Semantic Cache)",
        "Trả lời nhanh câu hỏi chính sách/SKU lặp lại bằng semantic cache.",
        'Câu hỏi "Quy định mua băng keo đóng hàng thế nào?" có độ tương đồng >= 0.92.',
        "Lấy câu trả lời trực tiếp từ vector cache, phản hồi dưới 1 giây, không gọi LLM Path D.",
        "P2",
    ),
    (
        "TC-P2P-007",
        "Định tuyến AI Path D (LLM API Review)",
        "Phân tích rủi ro pháp lý hợp đồng lớn (>100M VND) và giới hạn quyền quyết định của AI.",
        "Tải lên hợp đồng băng chuyền phân loại tự động trị giá 150M VND.",
        "Chuyển Path D phân tích điều khoản phạt SLA; bắt buộc chữ ký số CFO và Ban Giám đốc.",
        "P0",
    ),
    (
        "TC-P2P-008",
        "Đối chiếu tự động (3-Way Match)",
        "Tự động khớp hóa đơn hoàn toàn sạch (perfect match) để tối ưu thời gian thanh toán.",
        "PO 30M VND, Goods Receipt nhận đủ 100%, Invoice khớp 100% đơn giá và số lượng.",
        'Đối chiếu thành công, đánh dấu "Sẵn sàng thanh toán" và chuyển hồ sơ kế toán.',
        "P0",
    ),
    (
        "TC-P2P-009",
        "Xử lý ngoại lệ (Exception Routing)",
        "Phát hiện hóa đơn sai lệch đơn giá so với PO gốc và định tuyến xử lý ngoại lệ.",
        "PO ghi đơn giá băng keo 20,000 VND/cuộn, hóa đơn NCC ghi 22,000 VND/cuộn.",
        "Phát hiện price variance, chặn thanh toán tự động, gán nhãn ngoại lệ và chuyển Kế toán.",
        "P1",
    ),
    (
        "TC-P2P-010",
        "Phân quyền & Bảo mật hệ thống",
        "Đảm bảo riêng tư dữ liệu và giới hạn quyền phê duyệt giữa các Hub.",
        "Tài khoản Hub Vận hành A truy cập hoặc duyệt PR của Hub Vận hành B.",
        'Chặn truy cập, trả lỗi "Access Denied" và ghi nhận hành vi vào Audit Log.',
        "P1",
    ),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    test_case_code TEXT,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS test_cases (
    code TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    module TEXT NOT NULL,
    scenario TEXT NOT NULL,
    inputs TEXT NOT NULL,
    expected_result TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'NOT_STARTED',
    workflow_id TEXT,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT,
    test_case_code TEXT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_summary_cache (
    report_key TEXT PRIMARY KEY,
    summary TEXT NOT NULL,
    provider TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seed_runs (
    seed_key TEXT PRIMARY KEY,
    completed_at TEXT NOT NULL
);
"""

_initialized: set[str] = set()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def db_path() -> Path:
    """Resolve the SQLite file path from DATABASE_URL on every call so tests can override it."""
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
    else:
        path = Path(__file__).resolve().parent.parent / "data" / "p2p.sqlite3"
    return path if path.is_absolute() else Path.cwd() / path


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    key = str(path)
    if key not in _initialized:
        _create_schema(connection)
        _initialized.add(key)
    return connection


def _create_schema(connection: sqlite3.Connection) -> None:
    with connection:
        connection.executescript(_SCHEMA)
        seed_key = "test-cases-v2"
        if connection.execute(
            "SELECT 1 FROM seed_runs WHERE seed_key = ?", (seed_key,)
        ).fetchone():
            return

        timestamp = now_iso()
        for index, case in enumerate(TEST_CASES):
            connection.execute(
                """
                INSERT OR IGNORE INTO test_cases
                    (code, position, module, scenario, inputs, expected_result, priority, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (case[0], index + 1, case[1], case[2], case[3], case[4], case[5], timestamp),
            )

        connection.execute(
            "INSERT INTO seed_runs (seed_key, completed_at) VALUES (?, ?)",
            (seed_key, timestamp),
        )


def init_db() -> None:
    connect().close()


def reset_cache() -> None:
    """Forget which database files were initialized (used by tests switching DATABASE_URL)."""
    _initialized.clear()


# --- workflows ---------------------------------------------------------------


def save_workflow(payload: dict[str, Any]) -> None:
    connection = connect()
    with connection:
        connection.execute(
            """
            INSERT INTO workflows (id, status, test_case_code, payload, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                test_case_code = excluded.test_case_code,
                payload = excluded.payload,
                updated_at = excluded.updated_at
            """,
            (
                payload["id"],
                payload["status"],
                payload.get("test_case_code"),
                json.dumps(payload, ensure_ascii=False),
                payload.get("created_at") or now_iso(),
                now_iso(),
            ),
        )
    connection.close()


def get_workflow(workflow_id: str) -> dict[str, Any] | None:
    connection = connect()
    row = connection.execute(
        "SELECT payload FROM workflows WHERE id = ?", (workflow_id,)
    ).fetchone()
    connection.close()
    return json.loads(row["payload"]) if row else None


def list_workflows() -> list[dict[str, Any]]:
    connection = connect()
    rows = connection.execute(
        "SELECT payload FROM workflows ORDER BY updated_at DESC"
    ).fetchall()
    connection.close()
    return [json.loads(row["payload"]) for row in rows]


# --- test cases --------------------------------------------------------------


def list_test_cases() -> list[dict[str, Any]]:
    connection = connect()
    rows = connection.execute("SELECT * FROM test_cases ORDER BY position").fetchall()
    connection.close()
    return [dict(row) for row in rows]


def get_test_case(code: str) -> dict[str, Any] | None:
    connection = connect()
    row = connection.execute("SELECT * FROM test_cases WHERE code = ?", (code,)).fetchone()
    connection.close()
    return dict(row) if row else None


def update_test_case(
    code: str,
    status: str | None = None,
    workflow_id: str | None = None,
    note: str | None = None,
) -> dict[str, Any] | None:
    if get_test_case(code) is None:
        return None
    connection = connect()
    with connection:
        connection.execute(
            """
            UPDATE test_cases SET
                status = COALESCE(?, status),
                workflow_id = COALESCE(?, workflow_id),
                note = COALESCE(?, note),
                updated_at = ?
            WHERE code = ?
            """,
            (status, workflow_id, note, now_iso(), code),
        )
    connection.close()
    return get_test_case(code)


# --- LLM summary cache -------------------------------------------------------


def get_llm_summary_cache(keys: list[str] | None = None) -> dict[str, dict[str, str]]:
    connection = connect()
    if keys:
        placeholders = ",".join("?" for _ in keys)
        rows = connection.execute(
            f"SELECT report_key, summary, provider, created_at, updated_at "
            f"FROM llm_summary_cache WHERE report_key IN ({placeholders})",
            keys,
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT report_key, summary, provider, created_at, updated_at "
            "FROM llm_summary_cache"
        ).fetchall()
    connection.close()
    return {row["report_key"]: dict(row) for row in rows}


def save_llm_summary(report_key: str, summary: str, provider: str) -> None:
    timestamp = now_iso()
    connection = connect()
    with connection:
        connection.execute(
            """
            INSERT INTO llm_summary_cache
                (report_key, summary, provider, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(report_key) DO UPDATE SET
                summary = excluded.summary,
                provider = excluded.provider,
                updated_at = excluded.updated_at
            """,
            (report_key, summary, provider, timestamp, timestamp),
        )
    connection.close()


# --- audit log ---------------------------------------------------------------


def add_audit_entry(
    actor: str,
    action: str,
    workflow_id: str | None = None,
    test_case_code: str | None = None,
) -> None:
    connection = connect()
    with connection:
        connection.execute(
            """
            INSERT INTO audit_log (workflow_id, test_case_code, actor, action, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (workflow_id, test_case_code, actor, action, now_iso()),
        )
    connection.close()


def list_audit_log(limit: int = 200) -> list[dict[str, Any]]:
    connection = connect()
    rows = connection.execute(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    connection.close()
    return [dict(row) for row in rows]