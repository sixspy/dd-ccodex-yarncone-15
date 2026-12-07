"""甲写法回归：染程未结案 -> 放行失败，正式出库签零增。"""
from __future__ import annotations

import pytest

from backend.outbound import service as outbound_svc
from tests.f15_support import (
    DYE_OPEN_LABEL,
    OPEN_VAT,
    anon_client,
    login_client,
    lot_by_id,
    reset_open_dye_lot,
    slips_for_lot,
    timeline_kinds,
    vat_row,
)


@pytest.fixture()
def open_lot():
    lot_id = reset_open_dye_lot()
    yield lot_id
    reset_open_dye_lot()


def test_release_unclosed_fails_and_formal_slip_zero(open_lot):
    """Core rule: 染程未结案不得放行出库, formal outbound slips stay zero."""
    client = login_client("outbound")
    r = client.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code != 200, r.text
    assert DYE_OPEN_LABEL in r.json().get("detail", "") or "染程未结案" in r.json().get(
        "detail", ""
    )
    assert slips_for_lot(open_lot) == []
    assert lot_by_id(open_lot)["status"] == "dyeing"


def test_sign_service_does_not_insert_formal_slip_when_unclosed(open_lot):
    """甲 failure guard: the outbound-slip service must not insert a formal slip."""
    with pytest.raises(Exception):
        outbound_svc.sign_outbound(open_lot, actor="出库台")
    assert outbound_svc.RELEASE_MODE == "jia"
    assert slips_for_lot(open_lot) == []


def test_release_before_close_order_fails_then_close_then_release(open_lot):
    """先放行后补结案 must fail; after a real close the release succeeds."""
    client = login_client("outbound")
    before = client.post("/api/outbound/release", json={"lot_id": open_lot})
    assert before.status_code != 200
    assert lot_by_id(open_lot)["dye_case_closed"] == 0
    assert slips_for_lot(open_lot) == []

    operator = login_client("yarn01")
    closed = operator.post(f"/api/vats/{OPEN_VAT}/close", json={"lot_id": open_lot})
    assert closed.status_code == 200, closed.text
    assert lot_by_id(open_lot)["dye_case_closed"] == 1

    after = client.post("/api/outbound/release", json={"lot_id": open_lot})
    assert after.status_code == 200, after.text
    slips = slips_for_lot(open_lot)
    assert len(slips) == 1 and slips[0]["released"] == 1
    assert lot_by_id(open_lot)["status"] == "shipped"


def test_close_flag_is_written_by_vat_service_only(open_lot):
    """出库账号不能自造结案旗."""
    out = login_client("outbound")
    r = out.post(f"/api/vats/{OPEN_VAT}/close", json={"lot_id": open_lot})
    assert r.status_code == 403, r.text
    assert lot_by_id(open_lot)["dye_case_closed"] == 0
    assert slips_for_lot(open_lot) == []


def test_outbound_account_cannot_bypass_close_flag(open_lot):
    out = login_client("outbound")
    r = out.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code != 200
    assert lot_by_id(open_lot)["dye_case_closed"] == 0
    assert slips_for_lot(open_lot) == []


def test_readonly_account_cannot_tear_slip(open_lot):
    viewer = login_client("viewer")
    r = viewer.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code == 403, r.text
    assert slips_for_lot(open_lot) == []


def test_unauthenticated_cannot_release(open_lot):
    anon = anon_client()
    r = anon.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code == 401
    assert slips_for_lot(open_lot) == []


def test_vat_occupancy_survives_denied_release(open_lot):
    """染缸服务/放行失败都不得清掉缸占用."""
    client = login_client("outbound")
    client.post("/api/outbound/release", json={"lot_id": open_lot})
    vat = vat_row(OPEN_VAT)
    assert vat is not None and vat["occupied_lot_id"] == open_lot
    assert lot_by_id(open_lot)["status"] == "dyeing"


def test_timeline_not_backfilled_with_dye_close(open_lot):
    """时间线不得补写一条染程结案来配合放行."""
    client = login_client("outbound")
    kinds_before = timeline_kinds(open_lot)
    client.post("/api/outbound/release", json={"lot_id": open_lot})
    kinds_after = timeline_kinds(open_lot)
    assert "dye_close" not in kinds_after
    assert "dye_start" in kinds_after
    assert kinds_after == kinds_before


def test_winding_meters_not_written_ahead_of_close(open_lot):
    """络筒米数不得提前写成已经下缸."""
    client = login_client("yarn01")
    before = lot_by_id(open_lot)
    assert before["upper_meters"] is None and before["lower_meters"] is None
    r = client.post(
        f"/api/cones/{open_lot}/meters",
        json={"upper_meters": 1000, "lower_meters": 1000, "bobbin_aligned": True},
    )
    assert r.status_code != 200
    after = lot_by_id(open_lot)
    assert after["upper_meters"] is None and after["lower_meters"] is None
    assert after["status"] == "dyeing"
    assert "winding" not in timeline_kinds(open_lot)


def test_colorfast_return_does_not_substitute_close(open_lot):
    """色牢度即使已回样，也要等结案才许放行."""
    assert lot_by_id(open_lot)["colorfast_pending"] == 0
    client = login_client("outbound")
    r = client.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code != 200
    assert slips_for_lot(open_lot) == []


def test_lifecycle_does_not_advance_unclosed_to_shipped(open_lot):
    """生命周期服务不得把该批推进到已出库."""
    board = login_client("yarn01").get("/api/shift-board").json()
    viaber = vat_row(OPEN_VAT)
    assert viaber["occupied_lot_id"] == open_lot
    health = login_client("yarn01").get(f"/api/lots/{open_lot}/health").json()
    assert health["lot"]["status"] == "dyeing"
    assert health["lot"]["status"] != "shipped"
    assert "染程未结案" in health["blockers"]


def test_shift_board_counts_stay_original(open_lot):
    """班次摘要里这批应仍在染；已放行计数与出库数保持原数."""
    client = login_client("yarn01")
    digest = client.get("/api/shift-board").json()["digest"]
    assert digest.get("released", 0) == 0
    assert digest["by_status"].get("dyeing", 0) >= 1
    assert digest["by_status"].get("shipped", 0) == 1
    lot = lot_by_id(open_lot)
    assert lot["status"] == "dyeing"


def test_single_release_persistence_mode(open_lot):
    """正确性口径只承认一种放行落库：甲，不许出现影子放行条."""
    assert outbound_svc.RELEASE_MODE == "jia"
    assert slips_for_lot(open_lot) == []
