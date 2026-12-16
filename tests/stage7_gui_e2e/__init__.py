"""Phase 7 P7-S8 真实 E2E 测试包。

真实链路：真实 SQLite ``001``→``023`` + 真实 FastAPI ASGI + 真实
``control_plane/web/*`` + 本地隔离真实 Git 仓库。全部临时目录 ``tempfile``
隔离、零仓库写入；沙箱拒绝 loopback 时 ASGI HTTP 类如实 ``skipTest``；
Playwright 缺失时由 pytest 脚本显式 ``pytest.fail``。
"""
