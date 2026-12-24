(function () {
  "use strict";
  SR.redirectIfLoggedIn();  // 已登录直接跳角色首页

  const loginForm = document.getElementById("login-form");
  const registerForm = document.getElementById("register-form");
  const loginBtn = document.getElementById("login-btn");
  const registerBtn = document.getElementById("register-btn");

  // 登录 / 注册表单切换（E-B：API-24 自助注册）
  document.getElementById("show-register").addEventListener("click", (e) => {
    e.preventDefault();
    loginForm.hidden = true;
    registerForm.hidden = false;
    registerForm.username.focus();
  });
  document.getElementById("show-login").addEventListener("click", (e) => {
    e.preventDefault();
    registerForm.hidden = true;
    loginForm.hidden = false;
    loginForm.username.focus();
  });

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = loginForm.username.value.trim();
    const password = loginForm.password.value;
    if (password.length < 8 || password.length > 72) {
      SR.toast("密码长度须在 8~72 字符之间。", true);
      return;
    }
    loginBtn.disabled = true;
    try {
      const env = await SR.api("/auth/login", { method: "POST", body: { username, password } });
      SR.save(env.data.token, env.data.user);
      location.href = SR.user().role === "ADM" ? "/admin" : "/";
    } catch (err) {
      SR.toastError(err);
    } finally {
      loginBtn.disabled = false;
    }
  });

  registerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = registerForm.username.value.trim();
    const displayName = registerForm.displayName.value.trim();
    const password = registerForm.password.value;
    if (password.length < 8 || password.length > 72) {
      SR.toast("密码长度须在 8~72 字符之间。", true);
      return;
    }
    registerBtn.disabled = true;
    try {
      await SR.api("/auth/register", {
        method: "POST",
        body: { username, password, ...(displayName ? { displayName } : {}) },
      });
      SR.toast("注册成功，请登录。");
      registerForm.hidden = true;
      loginForm.hidden = false;
      loginForm.username.value = username;
      loginForm.password.focus();
    } catch (err) {
      SR.toastError(err);
    } finally {
      registerBtn.disabled = false;
    }
  });
})();
