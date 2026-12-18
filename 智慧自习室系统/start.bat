@echo off
setlocal
title 智慧自习室系统 · 一键启动
cd /d "%~dp0backend"

REM ================= 智慧自习室系统 一键启动（Windows 双击运行） =================
REM 幂等：重复运行安全（init-db / seed-demo / seed-dev-data 均自动跳过已有数据）。
REM 自定义端口：先执行 set PORT=8080 再运行本脚本。

REM ---------- 0. 选择 Python（优先 backend\.venv，其次 PATH 上的 python / py） ----------
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
%PY% -c "import sys" >nul 2>&1
if errorlevel 1 (
  where py >nul 2>&1 && set "PY=py"
)
%PY% -c "import sys" >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 Python，请安装 Python 3.11+ 并加入 PATH，或先创建 backend\.venv。
  pause
  exit /b 1
)

REM ---------- 1. 依赖 ----------
%PY% -c "import flask, flask_sqlalchemy, jwt, apscheduler" >nul 2>&1
if errorlevel 1 (
  echo [1/5] 首次运行：安装依赖（backendequirements.txt）...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后手动执行：python -m pip install -r requirements.txt
    pause
    exit /b 1
  )
) else (
  echo [1/5] 依赖已就绪。
)

set "FLASK_APP=wsgi"

REM ---------- 2. 数据库 ----------
echo [2/5] 初始化数据库（幂等，已有数据不受影响）...
%PY% -m flask init-db
if errorlevel 1 (
  echo [错误] init-db 失败。
  pause
  exit /b 1
)

REM ---------- 3. 三个固定演示账号 ----------
echo [3/5] 写入固定演示账号：admin（管理员）/ student（正常学生）/ blacklisted（黑名单学生）...
%PY% -m flask seed-demo
if errorlevel 1 (
  echo [错误] seed-demo 失败。
  pause
  exit /b 1
)

REM ---------- 4. 开发演示使用数据 ----------
echo [4/5] 生成开发演示使用数据（14 天历史 + 今日在用 + 明日预约；已有则跳过）...
%PY% -m flask seed-dev-data

REM ---------- 5. 启动服务 ----------
if "%PORT%"=="" set "PORT=5000"
echo [5/5] 启动服务（端口 %PORT%）...
echo.
echo   学生端     http://127.0.0.1:%PORT%/
echo   登录页     http://127.0.0.1:%PORT%/login
echo   管理台     http://127.0.0.1:%PORT%/admin
echo   健康检查   http://127.0.0.1:%PORT%/health
echo.
echo   演示账号   admin / admin123          （管理员）
echo              student / student123      （正常学生）
echo              blacklisted / blacklisted123（黑名单学生）
echo.
echo   按 Ctrl+C 停止服务。
echo.
%PY% wsgi.py

echo.
echo 服务已退出。
pause
