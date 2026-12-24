from __future__ import annotations

"""页面托管蓝图：同域伺服前端静态页（外观移植自原型 src/，数据一律走 /api/v1）。

仅返回静态 HTML；鉴权由页面 JS 调用 API 完成，这里不做会话判定（无模板渲染状态）。
"""
from pathlib import Path

from flask import Blueprint, send_from_directory

STATIC_DIR = Path(__file__).resolve().parent / "static"

web_bp = Blueprint("web", __name__)


@web_bp.get("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@web_bp.get("/login")
def login_page():
    return send_from_directory(STATIC_DIR, "login.html")


@web_bp.get("/admin")
def admin_page():
    return send_from_directory(STATIC_DIR, "admin.html")
