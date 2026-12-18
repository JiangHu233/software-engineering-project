from flask import Blueprint

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")

from . import v1 as _routes  # noqa: E402,F401  导入 v1 包以完成路由注册
