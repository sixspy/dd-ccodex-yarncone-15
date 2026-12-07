"""Shared fixtures for the yc-f15 (染程未结案禁放行出库) regression suite."""
from __future__ import annotations

from typing import Any

from backend.db import session, utc_now

OPEN_LOT = "YC-2604-07"
OPEN_VAT = "VAT-A1"
DYE_OPEN_LABEL = "染程未结案禁放行出库"


def reset_open_dye_lot(lot_code: str = OPEN_LOT) -> int:
    """Force the fixture batch back to the broken snapshot: dyeing + open case."""
    with session() as conn:
        row = conn.execute(
            "SELECT id FROM yarn_lots WHERE lot_code=?", (lot_code,)
        ).fetchone()
        if not row:
            raise AssertionError(f"seed missing lot {lot_code}")
        lot_id = int(row["id"])
        conn.execute(
            "UPDATE yarn_lots SET dye_case_closed=0, status='dyeing', vat_code=?, "
            "colorfast_pending=0, archived=0, sale_grade='mass', "
            "upper_meters=NULL, lower_meters=NULL, meters_txn_id=NULL WHERE id=?",
            (OPEN_VAT, lot_id),
        )
        conn.execute("DELETE FROM outbound_slips WHERE lot_id=?", (lot_id,))
        conn.execute(
            "DELETE FROM dye_timeline WHERE lot_id=? AND seq > 2", (lot_id,)
        )
        conn.execute(
            "UPDATE vat_registry SET valve_feedback_ok=1, occupied_lot_id=?, "
            "occupied_since=? WHERE vat_code=?",
            (lot_id, utc_now(), OPEN_VAT),
        )
    return lot_id


def slips_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM outbound_slips WHERE lot_id=? ORDER BY id", (lot_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def timeline_kinds(lot_id: int) -> list[str]:
    with session() as conn:
        rows = conn.execute(
            "SELECT event_kind FROM dye_timeline WHERE lot_id=? ORDER BY seq, id",
            (lot_id,),
        ).fetchall()
    return [r["event_kind"] for r in rows]


def vat_row(vat_code: str = OPEN_VAT) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM vat_registry WHERE vat_code=?", (vat_code,)
        ).fetchone()
    return dict(row) if row else None


def lot_by_id(lot_id: int) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM yarn_lots WHERE id=?", (lot_id,)
        ).fetchone()
    assert row is not None
    return dict(row)


def login_client(username: str = "yarn01", password: str | None = None):
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app)
    resp = client.post(
        "/api/auth/login",
        json={"username": username, "password": password or username},
    )
    assert resp.status_code == 200, resp.text
    return client


def anon_client():
    from fastapi.testclient import TestClient

    from backend.main import app

    return TestClient(app)
