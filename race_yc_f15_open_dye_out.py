"""并发双请求脚本（yarncone-15）：染程未结案时两人同时抢放行。

夹具：YC-2604-07 仍停在染色中（VAT-A1），结案旗未落。
正确口径下两路并发放行都必须失败，正式出库签零增。

用法：
  python -I race_yc_f15_open_dye_out.py --base http://127.0.0.1:13825
脚本只用标准库；默认登录 outbound/outbound（无则回退 yarn01/yarn01）。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import http.cookiejar
import json
import sys
import urllib.error
import urllib.request

TARGET_LOT = "YC-2604-07"


def main() -> int:
    parser = argparse.ArgumentParser(description="yarncone-15 未结案并发放行争用")
    parser.add_argument("--base", default="http://127.0.0.1:13825")
    parser.add_argument("--user", default="outbound")
    parser.add_argument("--password", default="outbound")
    args = parser.parse_args()

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(method: str, path: str, payload: dict | None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            args.base.rstrip("/") + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with opener.open(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                detail = json.loads(raw)
            except json.JSONDecodeError:
                detail = {"raw": raw}
            return exc.code, detail

    status, body = call(
        "POST",
        "/api/auth/login",
        {"username": args.user, "password": args.password},
    )
    if status != 200:
        # 回退车间账号
        status, body = call(
            "POST",
            "/api/auth/login",
            {"username": "yarn01", "password": "yarn01"},
        )
        if status != 200:
            print(f"[FATAL] 登录失败 {status}: {body}")
            return 2
        print("[LOGIN] yarn01 登录成功")
    else:
        print(f"[LOGIN] {args.user} 登录成功")

    status, body = call("GET", "/api/cones", None)
    if status != 200:
        print(f"[FATAL] 列批失败 {status}: {body}")
        return 2
    items = body.get("items") or body.get("lots") or []
    lot = next((item for item in items if item.get("lot_code") == TARGET_LOT), None)
    if lot is None:
        print(f"[FATAL] 找不到夹具批 {TARGET_LOT}")
        return 2
    lot_id = lot["id"]
    print(f"[FIXTURE] {TARGET_LOT} id={lot_id} status={lot.get('status')}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [
            pool.submit(call, "POST", "/api/outbound/release", {"lot_id": lot_id}),
            pool.submit(call, "POST", "/api/outbound/release", {"lot_id": lot_id}),
        ]
        results = [f.result() for f in futs]

    for i, (st, bd) in enumerate(results, 1):
        print(f"[RACE] 路{i} -> {st}: {bd.get('detail') or bd}")

    # 核对正式放行签仍为零
    status, desk = call("GET", "/api/outbound/desk", None)
    released = 0
    if status == 200:
        for row in desk.get("items") or desk.get("lots") or []:
            if int(row.get("lot_id") or row.get("id") or 0) == int(lot_id):
                released = int(row.get("released_count") or (1 if row.get("already_released") else 0))
                print(
                    f"[CHECK] desk can_release={row.get('can_release')} "
                    f"warning={row.get('warning')} released={released}"
                )
                break

    both_fail = all(st != 200 for st, _ in results)
    if both_fail and released == 0:
        print("[PASS] 未结案双路放行均失败，正式签零增")
        return 0

    print(f"[FAIL] both_fail={both_fail} released={released} results={results}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
