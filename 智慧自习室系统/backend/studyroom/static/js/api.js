/* 共享层：登录态存储 / API 封装 / toast / 格式化 / 页面守卫。
 * 约定：接口信封 {data,meta} / {error:{code,message,fields}}；JWT 放 localStorage（本机演示）。 */
(function () {
  "use strict";

  const TOKEN_KEY = "sr_token";
  const USER_KEY = "sr_user";

  function token() { return localStorage.getItem(TOKEN_KEY); }
  function user() {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); }
    catch { return null; }
  }
  function save(newToken, newUser) {
    localStorage.setItem(TOKEN_KEY, newToken);
    localStorage.setItem(USER_KEY, JSON.stringify(newUser));
  }
  function clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }
  function homeOf(role) { return role === "ADM" ? "/admin" : "/"; }

  /** 统一请求：返回整个信封 {data, meta}；失败抛 {code, message, fields}。 */
  async function api(path, opts) {
    const o = opts || {};
    const headers = {};
    const t = token();
    if (t) headers["Authorization"] = "Bearer " + t;
    if (o.body !== undefined) headers["Content-Type"] = "application/json";
    if (o.idem) headers["Idempotency-Key"] = crypto.randomUUID();  // UUIDv4（§3.7）
    let resp;
    try {
      resp = await fetch("/api/v1" + path, {
        method: o.method || "GET",
        headers,
        body: o.body === undefined ? undefined : JSON.stringify(o.body),
      });
    } catch (e) {
      throw { code: "NETWORK_ERROR", message: "网络请求失败，请确认后端已启动。", fields: {} };
    }
    let j = null;
    try { j = await resp.json(); } catch { /* 204 等无体响应 */ }
    if (!resp.ok) {
      const err = (j && j.error) || { code: "HTTP_" + resp.status, message: "请求失败。", fields: {} };
      if (resp.status === 401 && err.code === "UNAUTHENTICATED") {
        clear();
        location.href = "/login";
      }
      throw err;
    }
    return j || { data: null, meta: {} };
  }

  async function logout() {
    try { await api("/auth/logout", { method: "POST" }); } catch { /* 令牌失效也照常登出 */ }
    clear();
    location.href = "/login";
  }

  /* ---- 页面守卫 ---- */
  function redirectIfLoggedIn() {
    const u = user();
    if (token() && u) location.replace(homeOf(u.role));
  }
  function requireRole(role) {
    const u = user();
    if (!token() || !u) { location.replace("/login"); return null; }
    if (u.role !== role) { location.replace(homeOf(u.role)); return null; }
    return u;
  }
  /** 任一角色可进入（如管理员浏览座位页）；角色不在名单则弹回各自首页。 */
  function requireRoles(roles) {
    const u = user();
    if (!token() || !u) { location.replace("/login"); return null; }
    if (!roles.includes(u.role)) { location.replace(homeOf(u.role)); return null; }
    return u;
  }

  /* ---- toast ---- */
  function toast(message, isError) {
    let wrap = document.querySelector(".toast-wrap");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "toast-wrap";
      document.body.appendChild(wrap);
    }
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " error" : "");
    el.textContent = message;
    wrap.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }
  function toastError(err) {
    const extra = err && err.fields
      ? Object.values(err.fields).flat().join("；") : "";
    toast(extra ? err.message + "（" + extra + "）" : (err && err.message) || "操作失败。", true);
  }

  /* ---- 格式化 ---- */
  function _pad(n) { return String(n).padStart(2, "0"); }
  function isoDate(d) { return d.getFullYear() + "-" + _pad(d.getMonth() + 1) + "-" + _pad(d.getDate()); }
  function cut(iso) { return (iso || "").slice(0, 19); }
  function fmtDT(iso) {
    if (!iso) return "—";
    const s = cut(iso);
    return s.slice(5, 7) + "-" + s.slice(8, 10) + " " + s.slice(11, 16);
  }
  function fmtRange(a, b) {
    if (!a || !b) return "—";
    return fmtDT(a) + " — " + cut(b).slice(11, 16);
  }

  const RSV_TEXT = {
    BOOKED: "待签到", CHECKED_IN: "使用中", COMPLETED: "已完成",
    CANCELLED: "已取消", VIOLATED: "违约",
  };
  const RSV_CLASS = {
    BOOKED: "booked", CHECKED_IN: "checked_in", COMPLETED: "completed",
    CANCELLED: "cancelled", VIOLATED: "violation",
  };
  const SEAT_TEXT = {
    AVAILABLE: "可预约", BOOKED: "当日有预约 · 可选其他时段", IN_USE: "使用中",
    MAINTENANCE: "维护中", DISABLED: "已停用",
  };
  function seatClass(state) {
    return (state === "MAINTENANCE" || state === "DISABLED") ? "disabled"
      : (state === "BOOKED" || state === "IN_USE") ? "reserved" : "available";
  }
  const KIND_TEXT = {
    NO_SHOW: "超时未签到", NO_CHECKOUT: "超时未签退",
    EARLY_LEAVE: "提前离开", ON_SITE: "现场违规",
  };
  const ZONES = ["A区", "B区", "静音区", "靠窗区"];  // 与 init-db 区域字典种子一致；服务端字典校验兜底

  /** 公共页头（对应 v1 base.html 的 topbar）。 */
  function renderHeader(active) {
    const u = user();
    const el = document.getElementById("topbar");
    if (!el || !u) return;
    const isAdmin = u.role === "ADM";
    el.innerHTML = `
      <a class="brand" href="${homeOf(u.role)}"><span class="brand-mark">知</span><span>知时 <small>STUDY SPACE</small></span></a>
      <nav>
        <a href="/" ${active === "home" ? 'class="active"' : ""}>座位预约</a>
        ${isAdmin ? `<a href="/admin" ${active === "admin" ? 'class="active"' : ""}>管理台</a>` : ""}
      </nav>
      <div class="account"><span>${u.displayName} <small>${isAdmin ? "管理员" : "学生"}</small></span>
        <button class="link-button" id="logout-btn">退出</button></div>`;
    document.getElementById("logout-btn").addEventListener("click", logout);
  }

  window.SR = {
    api, save, clear, user, token, logout, toast, toastError,
    redirectIfLoggedIn, requireRole, requireRoles, renderHeader,
    isoDate, fmtDT, fmtRange,
    RSV_TEXT, RSV_CLASS, SEAT_TEXT, seatClass, KIND_TEXT, ZONES,
  };
})();
