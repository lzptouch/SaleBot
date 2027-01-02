# 后端测试目录说明

目录按“可被 pytest 收集的测试”和“测试辅助代码”分离：

- `test_*.py`：pytest 用例，统一在 `backend/` 下通过 `.venv/bin/python -m pytest -q` 执行。
- `helpers/`：测试公用夹具与数据构造方法，不被 pytest 直接收集；用例通过 `tests.helpers.<module>` 导入（如 `tests.helpers.mall_phase3`、`tests.helpers.mobile_auth`）。
- `fault/`：故障注入类测试及其辅助模块。
- `scripts/` 中的冒烟/巡检脚本不在本目录，统一放在 `backend/scripts/`，例如 `scripts/mall_e2e_smoke.py`。

新增测试时请遵循：

1. 文件名使用 `test_*.py`，测试函数使用 `test_*`；共享构造/清理逻辑放到 `helpers/` 或对应子目录，不新建顶层非 `test_` 模块。
2. 会写演示库的集成测试需自行清理数据，或在测试结束后按项目验证流程恢复。
3. 修改目录或移动测试文件后，同步更新 `.github/workflows/nightly.yml`、README 与文档中的命令和路径引用，并重新运行后端 Ruff 与全量 pytest。
