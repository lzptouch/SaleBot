"""评测目录：场景 / rubric / 评测集（只读）。

为什么单独一个模块（`17` F11「评测平台 UI」）：

* `POST /eval/judge` 只认 ``cases`` 数组和 ``cases_path``。后者是**服务端文件路径**，
  把它暴露给浏览器等于开了一个任意文件读取的口子 —— UI 不能传路径，只能传场景名；
* 场景到底有哪些、每个场景的 rubric 版本与维度、对应评测集有多少条，
  这些是「评测台」下拉框的数据源，此前只散落在 `scripts/` 与 `tests/evals/manifest.json` 里。

因此本模块把「场景 → rubric → 评测集」的解析锁在仓库内两个受控目录：

* rubric：``backend/prompts/eval/rubric_{scene}_v1.yaml``
* 评测集：``tests/evals/manifest.json`` 及其中声明的 JSONL

**不新建口径**：场景清单来自 manifest 与 rubric 文件的交集/并集，
用例条数直接读文件，不和 `tests/evals/eval_suite.py` 各算一套。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.shared.config import BACKEND_DIR
from app.shared.logger import get_logger
from app.shared.prompts import PROMPT_DIR

logger = get_logger(__name__)

#: rubric 目录（`judge_service.Rubric.load_default` 也是这一处）
RUBRIC_DIR = PROMPT_DIR / "platform" / "eval"
#: 仓库根（``backend`` 的上一级）
REPO_ROOT = BACKEND_DIR.parent
#: 评测集目录（`manifest.json` 所在目录）
EVAL_SETS_DIR = BACKEND_DIR / "tests" / "evals"

#: 单个字符串字段的展示上限 —— 防止把整篇 corpus 通过 HTTP 塞给浏览器
_MAX_TEXT = 4000
#: 递归裁剪的最大深度（用例是「输入轮次列表 + 期望字典」两层结构）
_MAX_DEPTH = 4


def _load_yaml(path: Path) -> Dict[str, Any]:
    import yaml

    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def is_within(path: Path, root: Path) -> bool:
    """``path`` 解析后是否仍在 ``root`` 内（拒绝 ``../`` 穿越与符号链接外逃）。"""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def load_manifest() -> Dict[str, Any]:
    """读取评测集清单；缺失或损坏时返回空字典（评测台降级为空列表，不 500）。"""
    manifest = EVAL_SETS_DIR / "manifest.json"
    if not manifest.exists():
        return {}
    try:
        return json.loads(manifest.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError) as exc:
        logger.warning("评测集清单读取失败（忽略）: %s", exc)
        return {}


def _manifest_sets() -> Dict[str, Dict[str, Any]]:
    sets: Dict[str, Dict[str, Any]] = {}
    for item in load_manifest().get("sets") or []:
        if not isinstance(item, dict):
            continue
        scene = str(item.get("scene") or "").strip()
        if scene:
            sets[scene] = item
    return sets


def _rubric_meta(scene: str) -> Optional[Dict[str, Any]]:
    path = RUBRIC_DIR / f"rubric_{scene}_v1.yaml"
    if not path.exists():
        return None
    try:
        data = _load_yaml(path)
    except Exception as exc:  # noqa: BLE001 - 单份 rubric 损坏不应拖垮整个目录
        logger.warning("rubric 解析失败: scene=%s, err=%s", scene, exc)
        return None
    dimensions: List[Dict[str, Any]] = []
    for item in data.get("dimensions") or []:
        if not isinstance(item, dict):
            continue
        dimensions.append(
            {
                "name": str(item.get("name") or ""),
                "title": str(item.get("title") or item.get("name") or ""),
                "weight": float(item.get("weight") or 0),
            }
        )
    return {
        "version": str(data.get("version") or "unknown"),
        "description": str(data.get("description") or ""),
        "dimensions": dimensions,
    }


def _scene_names() -> List[str]:
    names = set(_manifest_sets())
    for path in RUBRIC_DIR.glob("rubric_*_v1.yaml"):
        names.add(path.stem[len("rubric_") : -len("_v1")])
    return sorted(name for name in names if name)


def dataset_path(scene: str, dataset: Optional[str] = None) -> Optional[Path]:
    """解析场景对应的评测集文件；越界或不存在一律返回 ``None``。

    Args:
        scene: 场景名（与 rubric / manifest 一致）。
        dataset: 相对 ``tests/evals`` 的路径覆盖值；为空则用 manifest 声明的路径。
    """
    if dataset:
        candidate = (EVAL_SETS_DIR / dataset).resolve()
    else:
        entry = _manifest_sets().get(scene) or {}
        raw = str(entry.get("path") or "").strip()
        if not raw:
            return None
        candidate = (EVAL_SETS_DIR / raw).resolve()

    if not is_within(candidate, EVAL_SETS_DIR):
        logger.warning(
            "[EvalCatalog] 拒绝越界评测集路径: scene=%s, dataset=%s", scene, dataset
        )
        return None
    return candidate if candidate.is_file() else None


def _trim(value: Any, depth: int = 0) -> Any:
    """递归裁剪长字符串与深嵌套（只影响展示，不改语义）。"""
    if depth > _MAX_DEPTH:
        return "…"
    if isinstance(value, str):
        return value if len(value) <= _MAX_TEXT else f"{value[:_MAX_TEXT]}…"
    if isinstance(value, dict):
        return {str(key): _trim(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_trim(item, depth + 1) for item in value]
    return value


def sanitize_case(case: Dict[str, Any]) -> Dict[str, Any]:
    """裁剪成前端可安全渲染的形态（未知字段保留，但限制长度与深度）。"""
    if not isinstance(case, dict):
        return {"id": "", "input": str(case), "expect": {}, "tags": [], "source": ""}
    payload = _trim(case)
    payload.setdefault("id", "")
    payload.setdefault("tags", [])
    return payload


def _read_cases(path: Path) -> List[Dict[str, Any]]:
    """逐行读 JSONL（单行损坏只跳过该行，与 ``eval_router._load_cases`` 同语义）。"""
    cases: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if isinstance(parsed, dict):
                    cases.append(parsed)
    except OSError as exc:
        logger.warning("[EvalCatalog] 评测集读取失败: %s, err=%s", path, exc)
        return []
    return cases


def load_cases(
    scene: str, dataset: Optional[str] = None, limit: Optional[int] = None
) -> Dict[str, Any]:
    """读取某场景的评测集。

    Returns:
        ``{"scene","dataset","total","cases"}``；评测集缺失时 ``total=0``、``cases=[]``
        且 ``dataset`` 为空串（HTTP 层据此返回可读的提示，而不是抛错）。
    """
    path = dataset_path(scene, dataset)
    if path is None:
        return {"scene": scene, "dataset": "", "total": 0, "cases": []}
    cases = _read_cases(path)
    selected = cases if limit is None else cases[: max(0, int(limit))]
    return {
        "scene": scene,
        "dataset": str(path.relative_to(EVAL_SETS_DIR.resolve())),
        "total": len(cases),
        "cases": [sanitize_case(item) for item in selected],
    }


#: 评测台默认场景（前端默认选中第一项，必须是「主对话场景」而不是专项场景）
DEFAULT_SCENE = "private_chat"


def list_scenes() -> List[Dict[str, Any]]:
    """列出评测台可选的场景（含 rubric 维度与评测集规模）。

    排序：**可评测（有 rubric）在前** → **主场景 `private_chat` 置顶** → 其余按场景名字母序。

    第三级排序不能省：第 56 批加入 `intl` 后，纯字母序会让 `intl` 排到 `private_chat` 前面，
    前端默认选中第一项就变成「国际版专项场景」—— 用户进来想评主对话却评了专项集。
    """
    sets = _manifest_sets()
    rows: List[Dict[str, Any]] = []
    for scene in _scene_names():
        rubric = _rubric_meta(scene)
        entry = sets.get(scene) or {}
        path = dataset_path(scene)
        rows.append(
            {
                "scene": scene,
                "rubric_available": rubric is not None,
                "rubric_version": (rubric or {}).get("version", ""),
                "description": (rubric or {}).get("description", ""),
                "dimensions": (rubric or {}).get("dimensions", []),
                "dataset": (
                    {
                        "name": str(entry.get("path") or path.name),
                        "size": len(_read_cases(path)) if path else int(entry.get("size") or 0),
                    }
                    if path
                    else None
                ),
            }
        )
    rows.sort(
        key=lambda row: (
            not row["rubric_available"],
            row["scene"] != DEFAULT_SCENE,
            row["scene"],
        )
    )
    return rows


__all__ = [
    "EVAL_SETS_DIR",
    "REPO_ROOT",
    "RUBRIC_DIR",
    "dataset_path",
    "is_within",
    "list_scenes",
    "load_cases",
    "load_manifest",
    "sanitize_case",
]
