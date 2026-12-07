"""出库签盖章、捻度栏、放行闸门。

放行落库口径固定为「甲」：

    出库放行（正式签）与染程结案旗绑进同一数据库事务；
    未结案 -> 放行失败，正式出库签零增。

不设「乙」影子放行条：未结案时既可撕签也可放行的双写路径会把未出缸的纱
放走，因此本服务只承认一种放行落库（正式签），且必须在结案旗已落后才写。
"""
from __future__ import annotations

import secrets
from typing import Any

from backend.db import row_to_dict, session, utc_now, write_transaction
from backend.pending_cuts import colorfast_sample_blocks_outbound
from backend.pending_cuts import dye_open_blocks_outbound_release
from backend.pending_cuts import outbound_twist_prefill_before_print
from backend.pending_cuts import sample_yarn_marked_mass_sale

# 唯一正确口径：正式签与结案旗同一事务（甲）
RELEASE_MODE = "jia"


def list_slips(limit: int = 100) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM outbound_slips ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def _load_lot(conn, lot_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return row_to_dict(row)


def _release_gate(lot: dict[str, Any]) -> str | None:
    """返回阻塞原因；None 表示可放行。色牢度回样不能替代结案旗。"""
    if lot.get("colorfast_pending"):
        return colorfast_sample_blocks_outbound.RULE_LABEL
    if lot.get("sale_grade") == "sample":
        return sample_yarn_marked_mass_sale.RULE_LABEL
    if not lot.get("dye_case_closed"):
        # 主链路：染程未结案禁放行出库（哪怕色牢度已回样）
        return dye_open_blocks_outbound_release.RULE_LABEL
    return None


def sign_outbound(
    lot_id: int,
    *,
    actor: str,
    twist_value: float | None = None,
    prefill_twist: bool = False,
) -> dict[str, Any]:
    """盖正式出库签（放行）。未结案直接拒绝，正式签零增。"""
    if prefill_twist and twist_value is not None:
        outbound_twist_prefill_before_print.enforce({"lot_id": lot_id})
    with write_transaction() as conn:
        lot = _load_lot(conn, lot_id)
        if not lot:
            raise ValueError("纱批不存在")
        reason = _release_gate(lot)
        if reason:
            raise ValueError(reason)
        # 结案旗已在同一事务内校验通过；正式签唯一，重复撕签一律拒绝
        existing = conn.execute(
            "SELECT slip_code FROM outbound_slips WHERE lot_id=? AND released=1",
            (lot_id,),
        ).fetchone()
        if existing:
            raise ValueError("该纱批已有正式放行签，不得重复撕签")
        # 正式签与批状态同笔落库
        slip_code = f"OB-{lot['lot_code']}-{secrets.token_hex(3).upper()}"
        conn.execute(
            "INSERT INTO outbound_slips(lot_id,slip_code,twist_printed,twist_value,dye_stamp_ok,"
            "cone_stamp_ok,signed_at,released) VALUES(?,?,?,?,?,?,?,?)",
            (
                lot_id,
                slip_code,
                1 if twist_value is not None else 0,
                twist_value,
                1,
                1,
                utc_now(),
                1,
            ),
        )
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("shipped", lot_id))
    return {"ok": True, "slip_code": slip_code, "actor": actor, "mode": RELEASE_MODE}


def release_outbound(
    lot_id: int,
    *,
    actor: str,
    request_token: str | None = None,
) -> dict[str, Any]:
    """放行出库（出库页「放行」钮的正式路径）。

    甲口径：唯一落库 = 正式出库签。未结案 / 已有正式签 -> 失败，签数不变。
    request_token 仅作回执归属标记：后一条不得复用先成功那条的回执。
    """
    with write_transaction() as conn:
        lot = _load_lot(conn, lot_id)
        if not lot:
            raise ValueError("纱批不存在")
        reason = _release_gate(lot)
        if reason:
            raise ValueError(reason)
        existing = conn.execute(
            "SELECT slip_code FROM outbound_slips WHERE lot_id=? AND released=1",
            (lot_id,),
        ).fetchone()
        if existing:
            # 正式签已存在：不得复用其回执，也不得再增一张
            raise ValueError("该纱批已有正式放行签，不得重复撕签")
        slip_code = f"OB-{lot['lot_code']}-{secrets.token_hex(3).upper()}"
        conn.execute(
            "INSERT INTO outbound_slips(lot_id,slip_code,twist_printed,twist_value,dye_stamp_ok,"
            "cone_stamp_ok,signed_at,released) VALUES(?,?,?,?,?,?,?,?)",
            (lot_id, slip_code, 0, None, 1, 1, utc_now(), 1),
        )
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("shipped", lot_id))
    return {
        "ok": True,
        "slip_code": slip_code,
        "actor": actor,
        "mode": RELEASE_MODE,
        "request_token": request_token,
    }


def outbound_desk() -> dict[str, Any]:
    """出库页数据：每批给出放行钮是否可点，未结案一律禁用并给出告警。"""
    with session() as conn:
        lots = conn.execute(
            "SELECT id, lot_code, color_name, status, dye_case_closed, colorfast_pending, "
            "sale_grade FROM yarn_lots ORDER BY created_at DESC"
        ).fetchall()
        slips = conn.execute(
            "SELECT lot_id, COUNT(*) AS c FROM outbound_slips WHERE released=1 "
            "GROUP BY lot_id"
        ).fetchall()
    released_by_lot = {int(r["lot_id"]): int(r["c"]) for r in slips}
    items: list[dict[str, Any]] = []
    for r in lots:
        lot = row_to_dict(r) or {}
        reason = _release_gate(lot)
        already = released_by_lot.get(int(lot["id"]), 0) > 0
        can_release = reason is None and not already
        warning = reason or ("已放行" if already else "")
        items.append(
            {
                "lot_id": int(lot["id"]),
                "lot_code": lot["lot_code"],
                "color_name": lot["color_name"],
                "status": lot["status"],
                "dye_case_closed": bool(lot["dye_case_closed"]),
                "can_release": can_release,
                "release_blocked": not can_release,
                "warning": warning,
            }
        )
    return {"items": items, "mode": RELEASE_MODE}


def print_twist_on_slip(slip_code: str, twist_value: float) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM outbound_slips WHERE slip_code=?", (slip_code,)
        ).fetchone()
        if not row:
            raise ValueError("出库签不存在")
        if not row["twist_printed"]:
            conn.execute(
                "UPDATE outbound_slips SET twist_printed=1, twist_value=? WHERE slip_code=?",
                (twist_value, slip_code),
            )
        else:
            conn.execute(
                "UPDATE outbound_slips SET twist_value=? WHERE slip_code=?",
                (twist_value, slip_code),
            )
    return {"ok": True, "slip_code": slip_code, "twist_value": twist_value}
