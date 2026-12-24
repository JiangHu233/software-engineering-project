/* 管理台：统计卡 + 房间/座位看板维护 + 使用中违约登记 + 违约预约明细。
 * 外观移植自原型 src/templates/admin.html；统计由 /admin/* 接口拼装（/ops/metrics 仅 OPS 可用）。 */
(function () {
  "use strict";
  if (SR.requireRole("ADM") === null) return;
  SR.renderHeader("admin");

  const SEAT_STATE_TEXT = {
    AVAILABLE: "开放", BOOKED: "已约", IN_USE: "使用中",
    MAINTENANCE: "维护中", DISABLED: "已停用",
  };
  const roomBox = document.getElementById("admin-rooms");

  /* ---- 统计卡 ---- */
  async function loadStats() {
    try {
      const roomsEnv = await SR.api("/rooms?page=1&pageSize=100");
      const rooms = roomsEnv.data.items;
      document.getElementById("stat-rooms").textContent = rooms.length;
      document.getElementById("stat-seats").textContent =
        rooms.reduce((sum, r) => sum + r.seatCount, 0);
      const activeEnv = await SR.api(
        "/admin/reservations?status=BOOKED,CHECKED_IN&page=1&pageSize=1");
      document.getElementById("stat-active").textContent = activeEnv.meta.total;
      // 提前离开的预约状态是 COMPLETED（ST-04），按 hasViolation 标记统计而非 status=VIOLATED
      const violated = await loadViolatedItems();
      document.getElementById("stat-violated").textContent = violated.length;
    } catch (err) { SR.toastError(err); }
  }

  /** 全量取一页后按 hasViolation 过滤（演示规模足够；服务端无按违约过滤参数）。 */
  async function loadViolatedItems() {
    const env = await SR.api("/admin/reservations?page=1&pageSize=100");
    return env.data.items.filter((r) => r.hasViolation);
  }

  /* ---- 房间看板 ---- */
  async function loadBoard() {
    roomBox.innerHTML = '<p class="muted">加载中…</p>';
    try {
      const roomsEnv = await SR.api("/rooms?page=1&pageSize=100");
      const rooms = roomsEnv.data.items;
      roomBox.innerHTML = "";
      if (!rooms.length) { roomBox.innerHTML = '<p class="muted">暂无自习室。</p>'; return; }
      await Promise.all(rooms.map(async (room) => {
        let board = null;
        try { board = (await SR.api(`/admin/rooms/${room.roomId}/board`)).data; } catch { }
        roomBox.appendChild(renderRoomCard(room, board));
      }));
    } catch (err) {
      roomBox.innerHTML = "";
      SR.toastError(err);
    }
  }

  function renderRoomCard(room, board) {
    const card = document.createElement("article");
    card.className = "room-card admin-room";
    const summary = board
      ? Object.entries(board.summary)
        .filter(([, n]) => n > 0)
        .map(([k, n]) => `${LABELS[k] || k} <b>${n}</b>`)
        .join(" · ") || "—"
      : "看板加载失败";
    const seats = board ? board.seats.map((s) => seatItem(s)).join("")
      : '<p class="muted">暂无座位数据。</p>';
    card.innerHTML = `
      <div class="room-head"><div><span class="room-symbol">⌂</span><div><h3>${room.name}${room.active ? "" : "（已停用）"}</h3>
        <p>${room.location} <span>·</span> ${String(room.openHour).padStart(2, "0")}:00 — ${String(room.closeHour).padStart(2, "0")}:00</p></div></div></div>
      <div class="board-summary">${summary}</div>
      <div class="admin-seats">${seats}</div>
      <form class="inline-form add-seat-form" data-room="${room.roomId}" ${room.active ? "" : "hidden"}>
        <input name="seatLabel" required maxlength="20" placeholder="座位编号">
        <select name="zone" required>${SR.ZONES.map((z) => `<option>${z}</option>`).join("")}</select>
        <input name="features" placeholder="特性标签，逗号分隔">
        <button class="button small secondary">添加座位</button></form>`;
    card.querySelector(".add-seat-form").addEventListener("submit", addSeat);
    card.querySelectorAll("form.toggle-form").forEach((f) => {
      f.addEventListener("submit", (e) => toggleSeat(e, f));
    });
    return card;
  }

  const LABELS = { available: "空闲", booked: "已约", inUse: "使用中", maintenance: "维护", disabled: "停用" };

  function seatItem(s) {
    // E-F 修复：s.state 是 C-7 派生视图态（含 BOOKED/IN_USE），不能驱动操作；
    // 停用/恢复按钮一律按真实生命周期 s.seatState 渲染（在用座位可停用，ADR-2 联动终止）。
    const lifecycle = s.seatState || s.state;
    const off = lifecycle !== "AVAILABLE";
    const inUse = s.state === "IN_USE" || s.state === "BOOKED";
    const btnLabel = off ? "恢复" : (inUse ? "停用（联动终止）" : "停用");
    return `<div class="admin-seat state-${lifecycle}"><span>${s.seatLabel} <small>${SEAT_STATE_TEXT[s.state] || s.state}</small></span>
      <form class="toggle-form" data-seat="${s.seatId}" data-lifecycle="${lifecycle}">
        <input name="reason" maxlength="200" placeholder="停用原因" class="seat-reason" ${off ? "" : "hidden"}>
        <button class="text-action">${off ? "恢复" : btnLabel}</button></form></div>`;
  }

  async function toggleSeat(e, form) {
    e.preventDefault();
    const seatId = Number(form.dataset.seat);
    const lifecycle = form.dataset.lifecycle;
    let body;
    if (lifecycle === "AVAILABLE") {
      const reasonInput = form.querySelector("input[name=reason]");
      if (reasonInput.hidden) {           // 第一步：展开原因输入
        reasonInput.hidden = false;
        reasonInput.focus();
        form.querySelector("button").textContent = "确认";
        return;
      }
      const reason = reasonInput.value.trim();
      if (!reason) { SR.toast("停用座位必须填写原因。", true); return; }
      body = { state: "DISABLED", reason };
    } else {
      body = { state: "AVAILABLE" };      // 恢复无需原因
    }
    try {
      const env = await SR.api(`/admin/seats/${seatId}`, { method: "PATCH", idem: true, body });
      const n = env.data.cancelledReservations;
      const ended = env.data.endedCheckIns;
      SR.toast(ended ? `座位已停用，终止 ${ended} 笔使用中预约。`
        : (n ? `座位状态已更新，联动取消 ${n} 笔未来预约。` : "座位状态已更新。"));
      await Promise.all([loadBoard(), loadStats(), loadInUse()]);
    } catch (err) { SR.toastError(err); }
  }

  async function addSeat(e) {
    e.preventDefault();
    const form = e.target;
    const roomId = Number(form.dataset.room);
    const features = form.features.value.split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
    try {
      await SR.api(`/admin/rooms/${roomId}/seats`, {
        method: "POST", idem: true,
        body: { seatLabel: form.seatLabel.value.trim(), zone: form.zone.value, features },
      });
      SR.toast("座位已添加。");
      form.reset();
      await Promise.all([loadBoard(), loadStats()]);
    } catch (err) { SR.toastError(err); }
  }

  document.getElementById("add-room-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await SR.api("/admin/rooms", {
        method: "POST", idem: true,
        body: {
          name: f.name.value.trim(), location: f.location.value.trim(),
          openHour: Number(f.openHour.value), closeHour: Number(f.closeHour.value),
        },
      });
      SR.toast("自习室已创建。");
      f.reset();
      f.openHour.value = 8; f.closeHour.value = 22;
      await Promise.all([loadBoard(), loadStats()]);
    } catch (err) { SR.toastError(err); }
  });

  /* ---- 正在使用 + 现场违约登记 ---- */
  async function loadInUse() {
    const rows = document.getElementById("inuse-rows");
    try {
      const env = await SR.api("/admin/reservations/in-use?page=1&pageSize=50");
      const items = env.data.items;
      if (!items.length) {
        rows.innerHTML = '<tr><td class="empty" colspan="4">当前没有正在使用中的座位。</td></tr>';
        return;
      }
      rows.innerHTML = items.map((r) => `
        <tr><td>${r.userDisplayName}</td><td>${r.roomName} · ${r.seatLabel}</td>
          <td>${SR.fmtRange(r.startsAt, r.endsAt)}（剩 ${r.minutesUntilEnd} 分钟）</td>
          <td><form class="inline-form vio-form" data-id="${r.reservationId}">
            <input name="reason" required maxlength="300" placeholder="违约类型与原因">
            <button class="text-action danger-text">登记违约</button></form></td></tr>`).join("");
      rows.querySelectorAll(".vio-form").forEach((f) => f.addEventListener("submit", registerViolation));
    } catch (err) {
      rows.innerHTML = '<tr><td class="empty" colspan="4">加载失败。</td></tr>';
      SR.toastError(err);
    }
  }

  async function registerViolation(e) {
    e.preventDefault();
    const form = e.target;
    try {
      const env = await SR.api(`/admin/reservations/${form.dataset.id}/violations`, {
        method: "POST", idem: true,
        body: { kind: "ON_SITE", reason: form.reason.value.trim() },   // Q-22：kind 仅 ON_SITE
      });
      SR.toast(env.data.blacklistTriggered
        ? `违约已登记；该学生已达阈值，进入黑名单至 ${SR.fmtDT(env.data.blacklistUntil)}。`
        : "违约已登记并留痕。");
      form.reset();
      await Promise.all([loadInUse(), loadViolated(), loadStats()]);
    } catch (err) { SR.toastError(err); }
  }

  /* ---- 违约预约 + 明细展开 ---- */
  async function loadViolated() {
    const rows = document.getElementById("violated-rows");
    try {
      const items = await loadViolatedItems();
      if (!items.length) {
        rows.innerHTML = '<tr><td class="empty" colspan="4">目前没有违约记录。</td></tr>';
        return;
      }
      rows.innerHTML = items.map((r) => `
        <tr><td>${r.userDisplayName}</td><td>${r.roomName} · ${r.seatLabel}</td>
          <td>${SR.fmtRange(r.startsAt, r.endsAt)}</td>
          <td><button class="muted-link detail-btn" data-id="${r.reservationId}">展开明细</button>
              <div class="detail-box" hidden>加载中…</div></td></tr>`).join("");
      rows.querySelectorAll(".detail-btn").forEach((btn) => {
        btn.addEventListener("click", () => toggleDetail(btn));
      });
    } catch (err) {
      rows.innerHTML = '<tr><td class="empty" colspan="4">加载失败。</td></tr>';
      SR.toastError(err);
    }
  }

  async function toggleDetail(btn) {
    const box = btn.parentElement.querySelector(".detail-box");
    if (box.hidden) {
      box.hidden = false;
      try {
        const env = await SR.api(`/reservations/${btn.dataset.id}`);
        const vs = env.data.violations || [];
        box.innerHTML = vs.length
          ? vs.map((v) => `<div class="v-item"><span class="v-kind">${SR.KIND_TEXT[v.kind] || v.kind}</span>
              <span>${v.reason}</span><span class="muted">${SR.fmtDT(v.createdAt)} · 登记：${v.operatorDisplayName || "系统"}</span></div>`).join("")
          : "该预约处于违约状态，但无逐条违约明细。";
        btn.textContent = "收起明细";
      } catch (err) { box.hidden = true; SR.toastError(err); return; }
    } else {
      box.hidden = true;
      btn.textContent = "展开明细";
    }
  }

  /* ---- 黑名单管理（E-A：API-21/22） ---- */
  const SOURCE_TEXT = { AUTO: "违约自动", MANUAL: "管理员加入" };
  async function loadBlacklist() {
    const rows = document.getElementById("blacklist-rows");
    try {
      const env = await SR.api("/admin/blacklist?activeOnly=true&page=1&pageSize=50");
      const items = env.data.items;
      if (!items.length) {
        rows.innerHTML = '<tr><td class="empty" colspan="6">当前没有在限制期的学生。</td></tr>';
        return;
      }
      rows.innerHTML = items.map((b) => `
        <tr><td><b>${b.displayName || b.username}</b> <small>#${b.userId}</small></td>
          <td>${SOURCE_TEXT[b.source] || b.source}（本学期第 ${b.entriesInTerm} 次）</td>
          <td>${SR.fmtDT(b.enteredAt)}</td><td>${SR.fmtDT(b.until)}</td>
          <td><span class="status violation">限制中</span></td>
          <td><form class="inline-form release-form" data-bl="${b.blacklistId}">
            <input name="reason" required maxlength="200" placeholder="解除原因">
            <button class="text-action">解除</button></form></td></tr>`).join("");
      rows.querySelectorAll(".release-form").forEach((f) => {
        f.addEventListener("submit", releaseBlacklist);
      });
    } catch (err) {
      rows.innerHTML = '<tr><td class="empty" colspan="6">加载失败。</td></tr>';
      SR.toastError(err);
    }
  }

  async function releaseBlacklist(e) {
    e.preventDefault();
    const form = e.target;
    try {
      const env = await SR.api(`/admin/blacklist/${form.dataset.bl}/release`, {
        method: "POST", idem: true,
        body: { reason: form.reason.value.trim() },
      });
      SR.toast(`已解除限制（原限制至 ${SR.fmtDT(env.data.until)}），该学生现在可以预约。`);
      await loadBlacklist();
    } catch (err) { SR.toastError(err); }
  }

  document.getElementById("add-blacklist-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const env = await SR.api("/admin/blacklist", {
        method: "POST", idem: true,
        body: { userId: Number(f.userId.value), days: Number(f.days.value),
                reason: f.reason.value.trim() },
      });
      SR.toast(`已加入黑名单，限制至 ${SR.fmtDT(env.data.until)}。`);
      f.reset(); f.days.value = 7;
      await loadBlacklist();
    } catch (err) { SR.toastError(err); }
  });

  /* ---- 按时段上座率（E-D：API-26，口径 C-8） ---- */
  async function renderStats() {
    const panel = document.getElementById("stats-panel");
    const dateStr = document.getElementById("stats-date").value;
    if (!dateStr) { SR.toast("请选择统计日期。", true); return; }
    const roomId = document.getElementById("stats-room").value;
    const qs = `date=${dateStr}` + (roomId ? `&roomId=${roomId}` : "");
    try {
      const env = await SR.api(`/admin/stats/occupancy?${qs}`);
      const rooms = env.data.rooms;
      if (!rooms.length) { panel.innerHTML = '<p class="muted">没有可统计的自习室。</p>'; return; }
      panel.innerHTML = rooms.map((room) => {
        const maxH = room.closeHour;
        const bars = room.hours.map((h) => {
          const pct = Math.round((h.occupancyRate ?? 0) * 100);
          const reserved = Math.round((h.reservedRate ?? 0) * 100);
          return `<div class="stat-bar" title="${String(h.hour).padStart(2, "0")}:00 上座 ${pct}%（已约 ${reserved}%）">
            <div class="stat-bar-fill" style="height:${pct}%"></div>
            <div class="stat-bar-ghost" style="height:${Math.max(reserved - pct, 0)}%"></div>
            <small>${String(h.hour).padStart(2, "0")}</small></div>`;
        }).join("");
        const dayRate = room.summary.dayOccupancyRate == null
          ? "—" : Math.round(room.summary.dayOccupancyRate * 100) + "%";
        return `<div class="room-head"><div><span class="room-symbol">⌂</span><div><h3>${room.roomName}</h3>
            <p>可用座位 ${room.availableSeats} · 当日总上座率 <b>${dayRate}</b>（灰框 = 已约未到）</p></div></div></div>
          <div class="stat-chart">${bars}</div>`;
      }).join("");
    } catch (err) {
      panel.innerHTML = '<p class="muted">统计加载失败。</p>';
      SR.toastError(err);
    }
  }
  document.getElementById("stats-form").addEventListener("submit", (e) => {
    e.preventDefault();
    renderStats();
  });

  /* ---- 到场签到码（E-C：API-25） ---- */
  document.getElementById("issue-code-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const roomId = document.getElementById("code-room").value;
    if (!roomId) { SR.toast("请选择自习室。", true); return; }
    const display = document.getElementById("code-display");
    try {
      const env = await SR.api(`/admin/rooms/${roomId}/checkin-code`, {
        method: "POST", idem: true, body: {},
      });
      display.innerHTML = `当日签到码：<b class="checkin-code">${env.data.code}</b>` +
        (env.data.rotated ? "（已轮换，旧码失效）" : "（当日有效）");
      SR.toast(env.data.rotated ? "签到码已轮换，旧码立即失效。" : "签到码已生成。");
    } catch (err) { SR.toastError(err); }
  });

  /* ---- 房间下拉（统计与签到码共用） ---- */
  async function fillRoomSelects() {
    try {
      const env = await SR.api("/rooms?page=1&pageSize=100");
      const opts = env.data.items
        .map((r) => `<option value="${r.roomId}">${r.name}</option>`).join("");
      const sel1 = document.getElementById("stats-room");
      const sel2 = document.getElementById("code-room");
      sel1.innerHTML = '<option value="">全部自习室</option>' + opts;
      sel2.innerHTML = opts;
    } catch { /* 下拉填充失败不阻塞页面 */ }
  }

  const today0 = new Date();
  document.getElementById("stats-date").value = SR.isoDate(today0);

  /* ---- 列表可折叠（E-F）：点击区块标题折叠/展开其后同级内容，直到下一个标题 ---- */
  document.querySelectorAll(".section-heading").forEach((h) => {
    const targets = [];
    let el = h.nextElementSibling;
    while (el && !el.classList.contains("section-heading") && el.tagName !== "SECTION") {
      targets.push(el);
      el = el.nextElementSibling;
    }
    if (!targets.length) return;
    h.classList.add("collapsible");
    h.title = "点击折叠 / 展开";
    const caret = document.createElement("span");
    caret.className = "collapse-caret";
    caret.textContent = "▾";
    h.appendChild(caret);
    h.addEventListener("click", () => {
      const hide = !targets[0].hidden;
      targets.forEach((t) => { t.hidden = hide; });
      caret.textContent = hide ? "▸" : "▾";
    });
  });

  loadStats();
  loadBoard();
  loadInUse();
  loadViolated();
  loadBlacklist();
  fillRoomSelects();
})();
