# 络筒染色纱批台 · 裁切口清单

下列规则在 `backend/pending_cuts/` 中以空桩登记，生产路径须实现 `enforce` 或等价硬闸，禁止静默放行。

| 模块文件 | 规则句 |
| --- | --- |
| moisture_over_limit_blocks_winding | 含水超标禁上络筒 |
| colorfast_sample_blocks_outbound | 色牢度样未回禁盖出库签 |
| bobbin_misalign_blocks_meters | 筒管未对位禁记络筒米数 |
| archived_lot_blocks_twist_edit | 纱批归档后禁改捻度点 |
| tension_empty_blocks_shift_estimate | 张力仪空读禁用班末估算顶替 |
| valve_feedback_blocks_dye_timer | 染缸阀反馈断禁开染程计时 |
| dual_creel_route_contention | 同筒架双路抢挂筒 |
| sample_yarn_marked_mass_sale | 试样纱被库页标成量产可售 |
| finished_missing_dual_stamp | 入成品缺染色加络筒双戳 |
| wrong_dye_rollback_or_shadow | 错染须整缸回退或影子扣留择一 |
| outbound_twist_prefill_before_print | 出库签未印前捻度栏禁预填 |
| lot_cross_vat_wrong_hang | 纱批号跨缸错挂致错源 |
| dual_request_vat_occupancy | 双请求抢染缸占用 |
| up_down_meters_same_transaction | 上筒米数与下筒米数须同笔对齐 |
| dye_open_blocks_outbound_release | 染程未结案禁放行出库 |

API 触点：`GET /api/pending-cuts` 列出全部裁切口标签。

## 已落实（yarncone-15 · 染程未结案禁放行出库）

- 放行落库口径固定为**甲**：`backend/outbound/service.py` 以 `BEGIN IMMEDIATE`
  写事务把「正式出库签」与「染程结案旗」绑在同一笔；未结案 -> 放行失败，正式签零增。
  不设乙影子放行条（`RELEASE_MODE == "jia"`）。
- `POST /api/outbound/release`：出库页放行钮路径；`GET /api/outbound/desk` 给出
  每批 `can_release`（未结案为 `false` 并给告警）。
- 结案旗只由染缸服务在 `POST /api/vats/{vat}/close` 写入，且要求操作角色；
  出库账号/只读账号不能自造这面旗。
- 未结案时 `POST /api/cones/{id}/meters` 拒绝，络筒米数不会提前写成已下缸。
