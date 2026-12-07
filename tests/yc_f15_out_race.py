"""争用回归：两人同时撕签（并发双请求抢放行）。

未结案时两路并发放行都必须失败，正式签仍是零张；先成功的回执不得被后一条复用。
"""
from __future__ import annotations

import threading

import pytest

from backend.outbound import service as outbound_svc
from tests.f15_support import (
    OPEN_VAT,
    login_client,
    lot_by_id,
    reset_open_dye_lot,
    slips_for_lot,
)


@pytest.fixture()
def open_lot():
    lot_id = reset_open_dye_lot()
    yield lot_id
    reset_open_dye_lot()


def _concurrent_release(lot_id: int, workers: int = 2):
    results: list[tuple[int, dict]] = []
    barrier = threading.Barrier(workers)

    def run():
        client = login_client("outbound")
        barrier.wait()
        r = client.post("/api/outbound/release", json={"lot_id": lot_id})
        results.append((r.status_code, r.json()))

    threads = [threading.Thread(target=run) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def test_two_concurrent_releases_on_open_case_both_fail(open_lot):
    results = _concurrent_release(open_lot)
    assert len(results) == 2
    assert all(status != 200 for status, _ in results), results
    assert slips_for_lot(open_lot) == []
    assert lot_by_id(open_lot)["status"] == "dyeing"


def test_concurrent_release_service_layer_both_denied(open_lot):
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def run():
        barrier.wait()
        try:
            outbound_svc.release_outbound(open_lot, actor="出库台", request_token="tok")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(errors) == 2
    assert slips_for_lot(open_lot) == []


def test_two_concurrent_releases_after_close_single_formal_slip(open_lot):
    """结案后两人同时撕签：只允许一张正式签；先成功的回执不被后一条复用."""
    operator = login_client("yarn01")
    assert operator.post(
        f"/api/vats/{OPEN_VAT}/close", json={"lot_id": open_lot}
    ).status_code == 200

    results: list[tuple[int, dict]] = []
    barrier = threading.Barrier(2)

    def run():
        client = login_client("outbound")
        barrier.wait()
        r = client.post("/api/outbound/release", json={"lot_id": open_lot})
        results.append((r.status_code, r.json()))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    codes = sorted(s for s, _ in results)
    assert codes.count(200) == 1, results
    slips = slips_for_lot(open_lot)
    assert len(slips) == 1
    winners = [body for s, body in results if s == 200]
    assert len(winners) == 1
    assert winners[0]["slip_code"]
    # 两路回执不得复用同一个签号
    all_codes = [body.get("slip_code") for s, body in results if s == 200]
    assert len(set(all_codes)) == 1
