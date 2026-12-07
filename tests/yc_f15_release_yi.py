"""乙写法回归：未结案的放行只进影子放行条；升正前出库栏零改。

这些测试以「乙」作为失败面：若系统用影子放行条冒充/自动升正正式签，
或用放行钮/批状态制造已可走的假象，即判红。甲落库口径下，影子条不得自己
变成正式签，出库服务必须只承认一种放行落库。
"""
from __future__ import annotations

import pytest

from backend.outbound import service as outbound_svc
from tests.f15_support import (
    DYE_OPEN_LABEL,
    anon_client,
    login_client,
    lot_by_id,
    reset_open_dye_lot,
    slips_for_lot,
    timeline_kinds,
    vat_row,
    OPEN_VAT,
)


@pytest.fixture()
def open_lot():
    lot_id = reset_open_dye_lot()
    yield lot_id
    reset_open_dye_lot()


def test_no_shadow_release_row_created(open_lot):
    """影子放行条不得落库；正式签仍为零张."""
    client = login_client("outbound")
    r = client.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code != 200, r.text
    # 无论甲/乙口径，出库全部放行条（正式 + 影子）都必须为空
    assert outbound_svc.list_slips() == []
    assert slips_for_lot(open_lot) == []


def test_release_desk_button_not_enabled(open_lot):
    """出库页放行钮必须保持禁用；批状态不得伪装可走."""
    desk = login_client("outbound").get("/api/outbound/desk").json()
    row = next(item for item in desk["items"] if item["lot_id"] == open_lot)
    assert row["can_release"] is False
    assert row["release_blocked"] is True
    assert row["warning"]


def test_batch_status_not_dressed_as_ready(open_lot):
    """批状态仍为染色中，不得像已可出库."""
    client = login_client("yarn01")
    lot = client.get(f"/api/cones/{open_lot}").json()["lot"]
    assert lot["status"] == "dyeing"
    assert lot["dye_case_closed"] == 0
    health = client.get(f"/api/lots/{open_lot}/health").json()
    assert health["outbound_score"] < 80
    assert "染程未结案" in health["blockers"]
    assert health["health_token"] != "teal-ok"


def test_shadow_never_self_promotes(open_lot):
    """结案前影子放行条不得自己变成正式签."""
    out = login_client("outbound")
    out.post("/api/outbound/release", json={"lot_id": open_lot})
    assert slips_for_lot(open_lot) == []
    # 再刷几次也不应自升正
    for _ in range(3):
        out.get("/api/outbound/desk")
    assert slips_for_lot(open_lot) == []


def test_release_after_close_is_atomic_promotion(open_lot):
    """结案旗落下后原子升正：一次刚好一张正式签."""
    out = login_client("outbound")
    assert out.post("/api/outbound/release", json={"lot_id": open_lot}).status_code != 200
    operator = login_client("yarn01")
    assert operator.post(
        f"/api/vats/{OPEN_VAT}/close", json={"lot_id": open_lot}
    ).status_code == 200
    r = out.post("/api/outbound/release", json={"lot_id": open_lot})
    assert r.status_code == 200, r.text
    slips = slips_for_lot(open_lot)
    assert len(slips) == 1
    assert slips[0]["released"] == 1


def test_lifecycle_service_does_not_ship_unclosed(open_lot):
    """生命周期服务/看板都不得把未结案批推进到已出库."""
    board = login_client("yarn01").get("/api/shift-board").json()
    row = next(v for v in board["vats"] if v["vat_code"] == OPEN_VAT)
    assert row["occupied"] is True
    assert row["status"] == "dyeing"
    digest = board["digest"]
    assert digest["by_status"].get("shipped", 0) == 1
    assert digest["by_status"].get("dyeing", 0) >= 1
    assert digest.get("released", 0) == 0


def test_vat_service_keeps_occupancy_when_denied(open_lot):
    vat = vat_row(OPEN_VAT)
    assert vat["occupied_lot_id"] == open_lot


def test_workspace_timeline_has_no_faked_close(open_lot):
    client = login_client("yarn01")
    kinds = timeline_kinds(open_lot)
    assert kinds[:2] == ["intake", "dye_start"]
    assert "dye_close" not in kinds
    events = client.get(f"/api/cones/{open_lot}/timeline").json()["events"]
    assert len(events) == 2
