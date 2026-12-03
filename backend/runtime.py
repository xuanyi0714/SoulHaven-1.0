"""把应用进程的临时文件与模型缓存固定在项目内，不修改系统环境。"""

import os
import tempfile
from pathlib import Path


def configure_runtime_paths(project_root: str | Path | None = None) -> dict[str, Path]:
    """在第三方模块初始化前调用；直接启动和 python -m 启动共用。"""
    root = (Path(project_root) if project_root is not None else Path(__file__).resolve().parents[1]).resolve()
    runtime = root / ".runtime"
    paths = {name: runtime / name for name in ("tmp", "cache", "data", "models")}
    for path in paths.values():
        if not path.resolve().is_relative_to(root):
            raise ValueError("运行时缓存路径必须位于项目内")
        path.mkdir(parents=True, exist_ok=True)
    temporary = str(paths["tmp"])
    for name in ("TEMP", "TMP", "TMPDIR", "SQLITE_TMPDIR"):
        os.environ[name] = temporary
    # tempfile 可能已由 Flask 等模块导入并缓存旧路径，需要同步更新。
    tempfile.tempdir = temporary
    os.environ["HF_HOME"] = str(paths["models"])
    os.environ["XDG_CACHE_HOME"] = str(paths["cache"])
    os.environ["XDG_DATA_HOME"] = str(paths["data"])
    return paths
