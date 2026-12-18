"""页面托管路由（web_bp）：静态 HTML 同域伺服，鉴权由页面 JS 调 API 完成。"""


def test_index_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "挑选座位".encode() in r.data
    assert b"/static/style.css" in r.data


def test_login_page(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert "登录系统".encode() in r.data


def test_admin_page(client):
    r = client.get("/admin")
    assert r.status_code == 200
    assert "管理台".encode() in r.data


def test_static_css_served(client):
    r = client.get("/static/style.css")
    assert r.status_code == 200
    assert b"seat-tile" in r.data
