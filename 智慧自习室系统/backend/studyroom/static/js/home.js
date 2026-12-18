/* 座位预约页：学生预约/签到签退/违约；管理员可进入浏览（不出预约表单、无个人区）。
 * 外观移植自原型 src/templates/index.html，数据源改为 /api/v1（JWT）。 */
(function () {
  "use strict";
  if (SR.requireRoles(["STU", "ADM"]) === null) return;
  SR.renderHeader("home");
  const isStudent = SR.user().role === "STU";

  const MAX_ADVANCE_DAYS = 7;          // 与规则参数 bookingWindowDays 默认一致；越界由服务端校验兜底
  const dateInput = document.getElementById("date");
  const roomsBox = document.getElementById("rooms");
  const mineRows = document.getElementById("mine-rows");

  function today() { return new Date(); }
  function initDate() {
    const t = today();
    dateInput.min = SR.isoDate(t);
    dateInput.max = SR.isoDate(new Date(t.getTime() + MAX_ADVANCE_DAYS * 864e5));
    dateInput.value = SR.isoDate(t);
    dateInput.addEventListener("change", loadRooms);
  }
  if (!isStudent) {
    // 管理员视角：只看座位状态，隐藏个人区（保留标题行显示视角提示）
    for (const id of ["mine-table", "violation-section", "blacklist-notice"]) {
      const el = document.getElementById(id);
      if (el) el.hidden = true;
    }
    document.getElementById("mine-hint").textContent = "管理员视角：仅浏览座位状态";
  }

  function hourOf(d) { return d.getHours(); }
  function startsValue(dayStr, h) { return dayStr + "T" + String(h).padStart(2, "0") + ":00:00"; }
  function endsValue(dayStr, h) {     // closeHour=24 → 次日 T00:00（§3.1 R-2）
    if (h >= 24) {
      const next = new Date(dayStr + "T00:00:00");
      return SR.isoDate(new Date(next.getTime() + 864e5)) + "T00:00:00";
    }
    return dayStr + "T" + String(h).padStart(2, "0") + ":00:00";
  }

  /* ---- 房间与座位 ---- */
  async function loadRooms() {
    const dayStr = dateInput.value;
    roomsBox.innerHTML = '<p class="muted">加载中…</p>';
    try {
      const env = await SR.api("/rooms?page=1&pageSize=100");
      const rooms = env.data.items;
      if (!rooms.length) { roomsBox.innerHTML = '<p class="muted">暂无开放的自习室。</p>'; return; }
      const cards = await Promise.all(rooms.map(async (room) => {
        let seats = [];
        try {
          const seatEnv = await SR.api(
            `/rooms/${room.roomId}/seats?date=${dayStr}&page=1&pageSize=100`);
          seats = seatEnv.data.items;
        } catch (e) { seats = []; }
        return renderRoom(room, seats, dayStr);
      }));
      roomsBox.innerHTML = "";
      cards.forEach((c) => roomsBox.appendChild(c));
    } catch (err) {
      roomsBox.innerHTML = "";
      SR.toastError(err);
    }
  }

  function renderRoom(room, seats, dayStr) {
    const section = document.createElement("section");
    section.className = "room-card";
    section.dataset.closeHour = room.closeHour;
    const legend = `<div class="legend"><span><i class="dot green"></i>可预约</span>` +
      `<span><i class="dot amber"></i>当日有预约（可订不冲突时段）</span>` +
      `<span><i class="dot gray"></i>维护中 / 停用</span></div>`;
    const tiles = seats.length
      ? seats.map((s) => renderTile(room, s, dayStr)).join("")
      : '<p class="muted">该自习室暂无座位。</p>';
    section.innerHTML = `
      <div class="room-head"><div><span class="room-symbol">⌂</span><div><h3>${room.name}</h3>
        <p>${room.location} <span>·</span> ${String(room.openHour).padStart(2, "0")}:00 — ${String(room.closeHour).padStart(2, "0")}:00</p></div></div>
        <div class="room-count">${room.seatCount} <small>个座位</small></div></div>
      <div class="seat-grid">${tiles}</div>${legend}`;

    section.querySelectorAll("form.booking-form").forEach((form) => {
      form.addEventListener("submit", (e) => book(e, form, dayStr));
      const startSel = form.querySelector("select[name=startsAt]");
      const seatId = Number(form.dataset.seatId);
      startSel.addEventListener("change", () => fillEndOptions(form, seatId, dayStr));
      fillEndOptions(form, seatId, dayStr);   // 初始即按可用时段填充结束选项
    });
    return section;
  }

  function renderTile(room, seat, dayStr) {
    const cls = SR.seatClass(seat.state);
    const icon = cls === "disabled" ? "×" : (cls === "reserved" ? "·" : seat.seatLabel.slice(-2));
    const features = Array.isArray(seat.features) ? seat.features.join(" · ") : (seat.features || "");
    let body;
    if (cls !== "available" || !isStudent) {
      // 非可约状态只展示文字；管理员浏览不出表单
      body = `<span class="seat-status">${cls === "available" ? "可预约" : (SR.SEAT_TEXT[seat.state] || seat.state)}</span>`;
    } else {
      const startOpts = startOptionValues(room, dayStr)
        .map((h) => `<option value="${h}">${String(h).padStart(2, "0")}:00</option>`).join("");
      body = `<form method="post" class="booking-form" data-seat-id="${seat.seatId}">
        <input type="hidden" name="seatId" value="${seat.seatId}">
        <label>开始<select name="startsAt" required>${startOpts}</select></label>
        <label>结束<select name="endsAt" required></select></label>
        <button class="button small" type="submit">预约</button></form>`;
    }
    return `<article class="seat-tile ${cls}"><div class="seat-icon">${icon}</div>
      <b>${seat.seatLabel}</b><small>${features}</small>${body}</article>`;
  }

  /** 可选开始整点：开放时段内且晚于当前时刻（R2 过去拒绝）。 */
  function startOptionValues(room, dayStr) {
    const now = new Date();
    const isToday = SR.isoDate(now) === dayStr;
    const curH = hourOf(now);
    const out = [];
    for (let h = room.openHour; h < room.closeHour; h++) {
      if (isToday && h <= curH) continue;
      out.push(h);
    }
    return out;
  }

  /** 选定开始后：拉取单座位逐小时 slots，结束选项仅保留 [start, end) 全程空闲的时段。 */
  async function fillEndOptions(form, seatId, dayStr) {
    const startSel = form.querySelector("select[name=startsAt]");
    const endSel = form.querySelector("select[name=endsAt]");
    const startH = Number(startSel.value);
    endSel.innerHTML = "";
    if (!startH) { endSel.innerHTML = '<option value="">先选开始</option>'; return; }
    let freeHours = null;
    try {
      const env = await SR.api(`/seats/${seatId}/availability?date=${dayStr}`);
      freeHours = new Set(env.data.slots
        .filter((s) => s.status === "AVAILABLE" && !s.reservedByMe)
        .map((s) => s.hour));
    } catch { freeHours = null; }   // 拉取失败退化为整段可选，冲突由服务端判定
    const room = form.closest(".room-card");
    const closeH = Number(room.dataset.closeHour || 24);
    const opts = [];
    for (let h = startH + 1; h <= closeH; h++) {
      if (freeHours) {
        let okAll = true;
        for (let t = startH; t < h; t++) if (!freeHours.has(t)) { okAll = false; break; }
        if (!okAll) break;          // 后续更长时段只会更差
      }
      opts.push(h);
    }
    endSel.innerHTML = opts.length
      ? opts.map((h) => `<option value="${h}">${endLabel(dayStr, h)}</option>`).join("")
      : '<option value="">无可用时段</option>';
  }
  function endLabel(dayStr, h) {
    if (h >= 24) return "24:00（次日）";
    return String(h).padStart(2, "0") + ":00";
  }

  async function book(e, form, dayStr) {
    e.preventDefault();
    const startH = Number(form.startsAt.value);
    const endH = Number(form.endsAt.value);
    if (!startH || !endH) { SR.toast("当前没有可选的预约时段。", true); return; }
    const payload = {
      seatId: Number(form.dataset.seatId),
      startsAt: startsValue(dayStr, startH),
      endsAt: endsValue(dayStr, endH),
    };
    try {
      await SR.api("/reservations", { method: "POST", idem: true, body: payload });
      SR.toast("预约成功，记得在开始后15分钟内签到。");
      await Promise.all([loadRooms(), loadMine()]);
    } catch (err) { SR.toastError(err); }
  }

  /* ---- 我的预约 ---- */
  async function loadMine() {
    try {
      const env = await SR.api("/me/reservations?page=1&pageSize=20");
      const items = env.data.items;
      document.getElementById("mine-hint").textContent =
        `最近 20 条记录 · 有效预约 ${env.meta.activeCount ?? 0} 个`;
      if (!items.length) {
        mineRows.innerHTML = '<tr><td colspan="4" class="empty">还没有预约，选一个喜欢的座位开始吧。</td></tr>';
        return;
      }
      mineRows.innerHTML = items.map((r) => {
        const badge = `<span class="status ${SR.RSV_CLASS[r.status] || ""}">${SR.RSV_TEXT[r.status] || r.status}</span>`;
        const btns = [];
        // E-F 修复：签到入口对全部待签到预约可见（此前只在 15 分钟窗口内出现，学生找不到入口）；
        // 窗口外点击由服务端给出明确窗口提示（CHECKIN_WINDOW_CLOSED 带 windowStart/End）。
        if (r.status === "BOOKED") {
          btns.push(`<form data-act="check-in" data-id="${r.reservationId}">` +
            `<button class="text-action" ${r.checkInEligible ? "" : 'title="当前不在签到窗口内，点击可查看窗口时间"'}>签到</button></form>`);
        }
        if (r.cancelEligible) btns.push(`<form data-act="cancel" data-id="${r.reservationId}"><button class="text-action danger-text">取消</button></form>`);
        if (r.checkOutEligible) btns.push(`<form data-act="check-out" data-id="${r.reservationId}"><button class="text-action">签退</button></form>`);
        return `<tr><td><b>${r.roomName} · ${r.seatLabel}</b></td>
          <td>${SR.fmtRange(r.startsAt, r.endsAt)}</td><td>${badge}</td>
          <td class="actions">${btns.length ? btns.join("") : "—"}</td></tr>`;
      }).join("");
      mineRows.querySelectorAll("form").forEach((f) => {
        f.addEventListener("submit", (e) => act(e, f.dataset.act, Number(f.dataset.id)));
      });
    } catch (err) {
      mineRows.innerHTML = '<tr><td colspan="4" class="empty">加载失败。</td></tr>';
      SR.toastError(err);
    }
  }

  const ACT_MSG = {
    "check-in": () => "签到成功，祝你学习愉快。",
    cancel: () => "预约已取消。",
    "check-out": (env) => env.data.violationCreated
      ? "已签退；提前离开达到阈值已记为违约。" : "签退成功，座位时段已释放。",
  };
  async function act(e, action, id) {
    e.preventDefault();
    const path = `/reservations/${id}/${action}`;
    try {
      let env;
      try {
        env = await SR.api(path, { method: "POST", idem: true, body: {} });
      } catch (err) {
        // 到场扫码签到（EFR-03）：服务端要求签到码时现场补输一次
        if (action === "check-in" && err.code === "CHECKIN_CODE_REQUIRED") {
          const code = prompt("该自习室已启用到场签到码，请输入门口屏幕显示的当日签到码：");
          if (!code) return;
          env = await SR.api(path, { method: "POST", idem: true, body: { checkinCode: code.trim() } });
        } else {
          throw err;
        }
      }
      SR.toast((ACT_MSG[action] || (() => "操作成功。"))(env));
      await Promise.all([loadMine(), loadViolations(), loadBlacklistHistory(), loadRooms()]);
    } catch (err) { SR.toastError(err); }
  }

  /* ---- 我的违约 + 黑名单提示（E-A02：进入时间与历史） ---- */
  const BLACKLIST_SOURCE_TEXT = { AUTO: "违约自动", MANUAL: "管理员加入" };
  async function loadViolations() {
    try {
      const env = await SR.api("/me/violations?page=1&pageSize=10");
      const { summary, items } = env.data;
      if (summary.blacklistActive) {
        const el = document.getElementById("blacklist-notice");
        el.hidden = false;
        const entered = summary.blacklistEnteredAt
          ? `（${SR.fmtDT(summary.blacklistEnteredAt)} 进入）` : "";
        el.innerHTML = `<div class="notice error">预约限制至 ${SR.fmtDT(summary.blacklistUntil)}${entered}；你仍可查看个人记录。</div>`;
      }
      const section = document.getElementById("violation-section");
      if (!items.length) { section.hidden = true; return; }
      section.hidden = false;
      document.getElementById("violation-rows").innerHTML = items.map((v) =>
        `<tr><td>${SR.KIND_TEXT[v.kind] || v.kind}</td><td>${v.reason}</td><td>${SR.fmtDT(v.createdAt)}</td></tr>`
      ).join("");
    } catch { /* 违约加载失败不打断主流程 */ }
  }

  async function loadBlacklistHistory() {
    const section = document.getElementById("blacklist-history-section");
    const rows = document.getElementById("blacklist-history-rows");
    try {
      const env = await SR.api("/me/blacklist");
      const items = env.data.items;
      if (!items.length) { section.hidden = true; return; }
      section.hidden = false;
      rows.innerHTML = items.map((b) => `
        <tr><td>${BLACKLIST_SOURCE_TEXT[b.source] || b.source}</td>
          <td>${SR.fmtDT(b.enteredAt)}</td><td>${SR.fmtDT(b.until)}</td>
          <td>${b.releasedAt ? SR.fmtDT(b.releasedAt) : "—"}</td>
          <td><span class="status ${b.active ? "violation" : "completed"}">${b.active ? "限制中" : "已解除"}</span></td></tr>`
      ).join("");
    } catch { /* 黑名单历史加载失败不打断主流程 */ }
  }

  initDate();
  loadRooms();
  if (isStudent) {
    loadMine();
    loadViolations();
    loadBlacklistHistory();
  }
})();
