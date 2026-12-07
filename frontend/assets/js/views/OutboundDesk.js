(function () {
  const STATUS = {
    queued: "待排缸",
    dyeing: "染色中",
    dyed: "染毕",
    wound: "已络筒",
    finished: "成品",
    shipped: "已出库",
  };

  window.OutboundDesk = {
    data() {
      return { rows: [], slips: [], err: "", ok: "" };
    },
    methods: {
      statusText(s) {
        return STATUS[s] || s;
      },
      async refresh() {
        try {
          const [desk, s] = await Promise.all([YarnApi.outboundDesk(), YarnApi.listSlips()]);
          this.rows = desk.items || [];
          this.slips = s.items || [];
        } catch (e) {
          this.err = e.message;
        }
      },
      async release(row) {
        this.err = "";
        this.ok = "";
        if (!row.can_release) {
          // 旗未落就把手收回：放行钮禁用时不得撕签
          this.err = row.warning || "染程未结案禁放行出库";
          return;
        }
        try {
          const r = await YarnApi.releaseOutbound(row.lot_id);
          this.ok = "正式放行签 " + r.slip_code;
          await this.refresh();
        } catch (e) {
          this.err = e.message;
        }
      },
    },
    mounted() {
      this.refresh();
    },
    template: `
      <div class="panel">
        <div class="panel-head">出库签台 · 放行与染程结案旗同笔</div>
        <div style="padding:12px 16px;display:flex;gap:12px;flex-wrap:wrap">
          <span class="err" v-if="err">{{ err }}</span>
          <span style="color:var(--ok)" v-if="ok">{{ ok }}</span>
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead>
              <tr>
                <th>批号</th><th>色号</th><th>批状态</th><th>结案旗</th><th>放行钮</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in rows" :key="r.lot_id">
                <td>{{ r.lot_code }}</td>
                <td>{{ r.color_name }}</td>
                <td>{{ statusText(r.status) }}</td>
                <td>{{ r.dye_case_closed ? '已落' : '未落' }}</td>
                <td>
                  <button class="btn btn-primary"
                          :disabled="!r.can_release"
                          :title="r.warning"
                          @click="release(r)">放行</button>
                  <span class="lot-meta" v-if="r.release_blocked" style="margin-left:8px">
                    {{ r.warning }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="panel-head" style="margin-top:12px">已落正式放行签</div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr><th>签号</th><th>纱批</th><th>捻度印</th><th>放行</th></tr></thead>
            <tbody>
              <tr v-for="s in slips" :key="s.id">
                <td>{{ s.slip_code }}</td>
                <td>{{ s.lot_id }}</td>
                <td>{{ s.twist_printed ? s.twist_value : '未印' }}</td>
                <td>{{ s.released ? '是' : '否' }}</td>
              </tr>
              <tr v-if="!slips.length"><td colspan="4" class="lot-meta">暂无正式签</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    `,
  };
})();
