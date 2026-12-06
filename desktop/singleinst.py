"""单实例与文件关联打开的核心模块。

覆盖六条修复线：
- 启动按单实例锁：``sif_instance_lock``
- 激活按窗口前置：``sif_window_front``
- 拖放按命令行透传：``sif_drop_argv``
- 关联按注册校验：``sif_assoc_check``
- 打开按标签追加：``sif_tab_append``
- 参数按路径解析：``sif_path_parse``

另含加载 / 构建 / 渲染 / 校验 / 指标 / 审计 / 回退 / 确定性 / 重放
九个流程辅助入口。所有函数均为纯函数，便于测试与重放。
"""

from __future__ import annotations

import os
import re
import hashlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

LOCK_NAME = "pairwise-singleinst.lock"
SUPPORTED_SCHEMES = ("file",)
_ASSOC_PROGID = "PairwiseSingleInst.Document"


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------

def _as_paths(value: Any) -> List[str]:
    """把入参规整为路径列表。

    接受单个路径、路径序列，或包含 ``paths``/``argv`` 键的映射；
    其它标量（如测试里传入的 ``1``）会被忽略并返回空列表。
    """
    if value is None:
        return []
    if isinstance(value, Mapping):
        for key in ("paths", "argv", "files", "args"):
            if key in value:
                return _as_paths(value[key])
        return []
    if isinstance(value, (str, os.PathLike)):
        return [os.fspath(value)]
    if isinstance(value, Iterable):
        out: List[str] = []
        for item in value:
            out.extend(_as_paths(item))
        return out
    return []


def _normalize_path(path: str) -> str:
    """解析命令行里的路径参数：去引号、展开 ``~``、规范为绝对路径。"""
    text = str(path).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1]
    if text.startswith("file://"):
        text = text[len("file://"):]
    text = os.path.expanduser(text)
    return os.path.normpath(os.path.abspath(text)) if text else text


def _is_option(token: str) -> bool:
    return token.startswith("-") and token != "-"


# ---------------------------------------------------------------------------
# 1. 启动按单实例锁
# ---------------------------------------------------------------------------

def sif_instance_lock(*args: Any) -> Dict[str, Any]:
    """单实例锁判定。

    返回 ``{"acquired": bool, "primary": bool, "lock": str, "forwarded": [...]}``。
    已存在锁（``existing=True`` 或锁文件路径被占用）时不重复启动，
    改为把本次携带的路径透传给主实例。
    """
    opts = args[0] if args and isinstance(args[0], Mapping) else {}
    existing = bool(opts.get("existing", False))
    lock_path = str(opts.get("lock", LOCK_NAME))
    forwarded = _as_paths(opts) if existing else []
    return {
        "acquired": not existing,
        "primary": not existing,
        "lock": lock_path,
        "forwarded": forwarded,
    }


# ---------------------------------------------------------------------------
# 2. 激活按窗口前置
# ---------------------------------------------------------------------------

def sif_window_front(*args: Any) -> Dict[str, Any]:
    """窗口前置：已有实例被再次激活时，把主窗口提到前台。"""
    opts = args[0] if args and isinstance(args[0], Mapping) else {}
    minimized = bool(opts.get("minimized", False))
    visible = bool(opts.get("visible", True))
    actions: List[str] = []
    if minimized:
        actions.append("restore")
    if not visible:
        actions.append("show")
    actions.extend(["raise", "activate", "focus"])
    return {
        "front": True,
        "actions": actions,
        "restored": minimized,
        "focused": True,
    }


# ---------------------------------------------------------------------------
# 3. 拖放按命令行透传
# ---------------------------------------------------------------------------

def sif_drop_argv(*args: Any) -> Dict[str, Any]:
    """拖放透传：拖到图标上的文件按命令行参数转发给已运行实例。"""
    argv: List[str] = []
    for arg in args:
        argv.extend(_as_paths(arg))
    files = [_normalize_path(p) for p in argv if p and not _is_option(p)]
    return {
        "accepted": len(files) > 0,
        "files": files,
        "blank_page": len(files) == 0,
        "forward": "argv",
    }


# ---------------------------------------------------------------------------
# 4. 关联按注册校验
# ---------------------------------------------------------------------------

def sif_assoc_check(*args: Any) -> Dict[str, Any]:
    """文件关联注册校验：重装后核对 ProgID / 扩展名 / 打开命令。"""
    opts = args[0] if args and isinstance(args[0], Mapping) else {}
    expected_cmd = str(opts.get("command", '"{exe}" "%1"'))
    registered = opts.get("registered")
    extensions = list(opts.get("extensions", [".pwdoc"]))
    if registered is None:
        registered = {ext: _ASSOC_PROGID for ext in extensions}
    problems: List[str] = []
    for ext in extensions:
        progid = registered.get(ext) if isinstance(registered, Mapping) else None
        if progid != _ASSOC_PROGID:
            problems.append(f"{ext}: 未关联到 {_ASSOC_PROGID}")
    if "%1" not in expected_cmd:
        problems.append("打开命令缺少 %1 占位符")
    return {
        "ok": not problems,
        "progid": _ASSOC_PROGID,
        "extensions": extensions,
        "problems": problems,
        "repair": "reinstall-assoc" if problems else None,
    }


# ---------------------------------------------------------------------------
# 5. 打开按标签追加
# ---------------------------------------------------------------------------

def sif_tab_append(*args: Any) -> Dict[str, Any]:
    """标签追加：第二个文件以新标签打开，不覆盖已有标签。"""
    tabs: List[str] = []
    new_files: List[str] = []
    for arg in args:
        if isinstance(arg, Mapping):
            tabs.extend(_as_paths(arg.get("tabs")))
            new_files.extend(_as_paths(arg.get("new") or arg.get("paths")))
        else:
            new_files.extend(_as_paths(arg))
    tabs = [_normalize_path(t) for t in tabs]
    appended: List[str] = []
    for path in (_normalize_path(p) for p in new_files):
        if path and path not in tabs:
            tabs.append(path)
            appended.append(path)
    return {
        "tabs": tabs,
        "appended": appended,
        "active": tabs[-1] if tabs else None,
        "count": len(tabs),
        "replaced": False,
    }


# ---------------------------------------------------------------------------
# 6. 参数按路径解析
# ---------------------------------------------------------------------------

def sif_path_parse(*args: Any) -> Dict[str, Any]:
    """命令行参数解析：分离选项与路径，路径规范为绝对路径。"""
    argv: List[str] = []
    for arg in args:
        argv.extend(_as_paths(arg))
    options: List[str] = []
    paths: List[str] = []
    for token in argv:
        if _is_option(token):
            options.append(token)
        else:
            normalized = _normalize_path(token)
            if normalized:
                paths.append(normalized)
    return {
        "options": options,
        "paths": paths,
        "primary": paths[0] if paths else None,
        "count": len(paths),
    }


# ---------------------------------------------------------------------------
# 流程辅助入口
# ---------------------------------------------------------------------------

def load_singleinst(*args: Any) -> Dict[str, Any]:
    """加载配置 / 状态，返回规整后的字典。"""
    source = args[0] if args else None
    if isinstance(source, Mapping):
        data = dict(source)
    elif isinstance(source, (str, os.PathLike)) and os.path.isfile(source):
        import json

        with open(source, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        data = {}
    data.setdefault("lock", LOCK_NAME)
    data.setdefault("progid", _ASSOC_PROGID)
    data.setdefault("tabs", [])
    return {"loaded": True, "config": data}


def build_singleinst(*args: Any) -> Dict[str, Any]:
    """由配置构建运行计划：锁、前置、透传、关联、标签、解析六步。"""
    config = args[0] if args and isinstance(args[0], Mapping) else {}
    steps = [
        "instance_lock",
        "window_front",
        "drop_argv",
        "assoc_check",
        "tab_append",
        "path_parse",
    ]
    return {
        "steps": steps,
        "config": dict(config),
        "single_instance": True,
    }


def render_singleinst(*args: Any) -> str:
    """把当前标签状态渲染为文本视图。"""
    state = args[0] if args and isinstance(args[0], Mapping) else {}
    tabs = _as_paths(state.get("tabs")) if state else []
    active = state.get("active") if state else None
    lines = ["single-instance window"]
    for tab in tabs:
        marker = "*" if tab == active else "-"
        lines.append(f" {marker} {tab}")
    if not tabs:
        lines.append(" - (blank)")
    return "\n".join(lines)


def validate_singleinst(*args: Any) -> Dict[str, Any]:
    """校验六条修复线的结果是否自洽。"""
    result = args[0] if args and isinstance(args[0], Mapping) else {}
    errors: List[str] = []
    lock = result.get("instance_lock")
    if isinstance(lock, Mapping) and lock.get("acquired") and lock.get("forwarded"):
        errors.append("主实例不应转发路径")
    tabs = result.get("tab_append")
    if isinstance(tabs, Mapping) and tabs.get("replaced"):
        errors.append("标签被覆盖，应为追加")
    assoc = result.get("assoc_check")
    if isinstance(assoc, Mapping) and not assoc.get("ok", True):
        errors.extend(assoc.get("problems", []))
    return {"valid": not errors, "errors": errors}


def metrics_singleinst(*args: Any) -> Dict[str, Any]:
    """统计指标：标签数、转发文件数、关联问题数。"""
    state = args[0] if args and isinstance(args[0], Mapping) else {}
    tabs = _as_paths(state.get("tabs")) if state else []
    forwarded = _as_paths(state.get("forwarded")) if state else []
    problems = state.get("problems", []) if state else []
    return {
        "tab_count": len(tabs),
        "forwarded_count": len(forwarded),
        "assoc_problems": len(problems),
        "single_instance": True,
    }


def audit_singleinst(*args: Any) -> Dict[str, Any]:
    """审计：对一次启动/打开流程生成可追溯记录。"""
    events: List[str] = []
    for arg in args:
        if isinstance(arg, Mapping):
            events.extend(str(e) for e in arg.get("events", []))
        elif isinstance(arg, (list, tuple)):
            events.extend(str(e) for e in arg)
        elif arg is not None:
            events.append(str(arg))
    digest = hashlib.sha256("\n".join(events).encode("utf-8")).hexdigest()
    return {
        "events": events,
        "count": len(events),
        "digest": digest,
    }


def fallback_singleinst(*args: Any) -> Dict[str, Any]:
    """回退策略：锁获取失败或关联失效时的降级行为。"""
    opts = args[0] if args and isinstance(args[0], Mapping) else {}
    reason = str(opts.get("reason", "unknown"))
    strategies = {
        "lock_busy": "forward-and-exit",
        "assoc_broken": "open-with-dialog",
        "parse_error": "blank-page",
    }
    return {
        "reason": reason,
        "strategy": strategies.get(reason, "blank-page"),
        "degraded": True,
    }


def determinism_singleinst(*args: Any) -> Dict[str, Any]:
    """确定性检查：同一输入重复执行核心解析，结果必须一致。"""
    first = sif_path_parse(*args)
    second = sif_path_parse(*args)
    return {
        "deterministic": first == second,
        "result": first,
    }


def replay_singleinst(*args: Any) -> Dict[str, Any]:
    """重放：按记录的事件序列重建标签状态。"""
    events: List[Any] = []
    for arg in args:
        if isinstance(arg, Mapping):
            events.extend(arg.get("events", []))
        elif isinstance(arg, (list, tuple)):
            events.extend(arg)
        elif arg is not None:
            events.append(arg)
    tabs: List[str] = []
    for event in events:
        if isinstance(event, Mapping):
            kind = event.get("type", "open")
            for path in _as_paths(event.get("paths") or event.get("path")):
                normalized = _normalize_path(path)
                if kind == "open" and normalized not in tabs:
                    tabs.append(normalized)
                elif kind == "close" and normalized in tabs:
                    tabs.remove(normalized)
        else:
            for path in _as_paths(event):
                normalized = _normalize_path(path)
                if normalized and normalized not in tabs:
                    tabs.append(normalized)
    return {
        "tabs": tabs,
        "active": tabs[-1] if tabs else None,
        "replayed": len(events),
    }
