"""出库签 API。

- ``/sign``   兼容老入口：盖正式出库签（同样受结案旗硬闸）。
- ``/release`` 出库页「放行」钮：未结案失败，正式签零增。
- ``/desk``   出库页数据：未结案批的放行钮保持禁用。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.auth import require_release_role
from backend.outbound import service as outbound_svc

router = APIRouter(prefix="/api/outbound", tags=["outbound"])


class SignBody(BaseModel):
    lot_id: int = Field(gt=0)
    twist_value: float | None = None
    prefill_twist: bool = False


class ReleaseBody(BaseModel):
    lot_id: int = Field(gt=0)
    request_token: str | None = None


class PrintTwistBody(BaseModel):
    slip_code: str
    twist_value: float = Field(gt=0)


@router.get("/slips")
def get_slips(_user=Depends(require_release_role)):
    return {"items": outbound_svc.list_slips()}


@router.get("/desk")
def get_desk(_user=Depends(require_release_role)):
    return outbound_svc.outbound_desk()


@router.post("/sign")
def post_sign(body: SignBody, _user=Depends(require_release_role)):
    actor = _user.get("display_name", "操作员")
    try:
        return outbound_svc.sign_outbound(
            body.lot_id,
            actor=actor,
            twist_value=body.twist_value,
            prefill_twist=body.prefill_twist,
        )
    except NotImplementedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/release")
def post_release(body: ReleaseBody, _user=Depends(require_release_role)):
    actor = _user.get("display_name", "操作员")
    try:
        return outbound_svc.release_outbound(
            body.lot_id,
            actor=actor,
            request_token=body.request_token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/print-twist")
def post_print_twist(body: PrintTwistBody, _user=Depends(require_release_role)):
    try:
        return outbound_svc.print_twist_on_slip(body.slip_code, body.twist_value)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
