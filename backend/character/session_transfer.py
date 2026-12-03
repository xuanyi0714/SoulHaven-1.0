"""当前会话的单文件 Markdown 导出，以及不绑定来源角色的新会话导入。"""

import json
import re
import shutil
import threading
from pathlib import Path

from backend.character.state import persistent_state
from backend.chat.distance import make_cursor, verify_cursor
from backend.chat.outputs import VALID_CHANNELS
from backend.chat.session import ChatSession, session_path
from backend.memory.sum_up_history import HistoryMemory

EXPORT_DIR = Path(__file__).resolve().parents[2] / "导出的聊天记录"
MAX_TRANSFER_BYTES = 64 * 1024 * 1024
PAYLOAD_START = "\n<!-- soulhaven-session-transfer:v1 -->\n```json\n"
PAYLOAD_END = "\n```\n"
EXPORT_LOCK = threading.RLock()


def export_name(value):
    """名称只作文件名和显示名称，拒绝 Windows 保留名与路径片段。"""
    if not isinstance(value, str):
        raise ValueError("请给导出的聊天记录起个名字")
    name = value.strip()
    if name.lower().endswith(".md"):
        name = name[:-3]
    if (not name or len(name) > 80 or name in {".", ".."} or name.endswith((".", " "))
            or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name)
            or name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
        raise ValueError("名称须为 1–80 字，不能包含路径、文件名禁用符号或保留名称")
    return name


def _records(text):
    try:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    except (ValueError, TypeError) as exc:
        raise ValueError("聊天恢复数据损坏") from exc
    for item in records:
        if (not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}
                or not isinstance(item.get("content"), str)
                or ("is_summary" in item and not isinstance(item["is_summary"], bool))
                or ("channel" in item and item["channel"] not in VALID_CHANNELS)
                or (item.get("is_summary") and item["role"] != "user")):
            raise ValueError("聊天恢复数据格式无效")
    return records


def _fenced(text, language):
    """按内容选围栏长度，聊天里的代码围栏不会截断导出章节。"""
    longest = max((len(match[0]) for match in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}" + ("" if text.endswith("\n") else "\n") + fence + "\n"


def export_session(session, name):
    """只读指定会话的完整归档与状态，独占创建命名 MD，绝不覆盖。"""
    from backend.llms import llms_main
    name = export_name(name)
    with session.operation_lock:
        directory = session_path(llms_main.CHARACTERS_DIR, session.english_name, session.session_id)
        original_md, original_json, digest_md = HistoryMemory._get_paths(session.english_name, session.session_id)
        paths = [original_md, original_json, digest_md, directory / "state.json"]
        if any(path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory.resolve()) for path in paths):
            raise ValueError("当前会话文件缺失或路径无效，未导出")
        if sum(path.stat().st_size for path in paths) > MAX_TRANSFER_BYTES:
            raise ValueError("当前会话过大，单份导出最多 64MB")
        original, structured, digest, state_text = [path.read_bytes().decode("utf-8-sig") for path in paths]
        _records(structured)
        state = json.loads(state_text)
        if not isinstance(state, dict):
            raise ValueError("当前会话状态损坏，未导出")
        state = persistent_state(state)
        payload = {"format": "soulhaven-session", "version": 1, "name": name,
                   "original_md": original, "original_json": structured, "digest_md": digest, "state": state}
        document = (f"# {name}\n\n灵栖 2.0 · 当前会话备份\n\n"
                    "## 原始聊天记录（original.md）\n\n" + _fenced(original, "markdown")
                    + "\n## 历史摘要（digest.md）\n\n" + _fenced(digest, "markdown")
                    + "\n## 角色状态\n\n" + _fenced(json.dumps(state, ensure_ascii=False, indent=2), "json")
                    + "\n## 会话恢复数据\n\n此部分用于完整导入，请连同前文一起保留。\n"
                    + PAYLOAD_START + json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + PAYLOAD_END)
        content = document.encode("utf-8")
        if len(content) > MAX_TRANSFER_BYTES:
            raise ValueError("当前会话过大，单份导出最多 64MB")
        with EXPORT_LOCK:
            root = EXPORT_DIR
            if root.is_symlink() or root.resolve() != root.absolute():
                raise ValueError("导出文件夹路径无效")
            root.mkdir(exist_ok=True)
            filename = name + ".md"
            if any(entry.name.casefold() == filename.casefold() for entry in root.iterdir()):
                raise FileExistsError("已存在同名的聊天记录，请换一个名字")
            target = root / filename
            stream = target.open("xb")
            try:
                with stream:
                    stream.write(content)
            except Exception:
                target.unlink(missing_ok=True)
                raise
        return {"filename": filename, "path": str(target.resolve())}


def parse_session_export(content):
    """只接受本应用导出的版本化 MD；校验完成前不创建任何会话。"""
    if not content or len(content) > MAX_TRANSFER_BYTES:
        raise ValueError("请选择不超过 64MB 的灵栖会话 Markdown 文件")
    try:
        text = content.decode("utf-8-sig").replace("\r\n", "\n")
        _, marker, body = text.rpartition(PAYLOAD_START)
        if not marker or not body.endswith(PAYLOAD_END):
            raise ValueError("文件不是完整的灵栖会话导出 Markdown")
        def reject_constant(value):
            raise ValueError("恢复数据包含非法数值")
        data = json.loads(body[:-len(PAYLOAD_END)], parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("会话文件损坏或不是 UTF-8 Markdown") from exc
    if (not isinstance(data, dict) or data.get("format") != "soulhaven-session"
            or type(data.get("version")) is not int or data["version"] != 1
            or set(data) != {"format", "version", "name", "original_md", "original_json", "digest_md", "state"}
            or any(not isinstance(data.get(key), str) for key in ("original_md", "original_json", "digest_md"))
            or not isinstance(data.get("state"), dict)):
        raise ValueError("会话恢复数据无效或版本暂不支持")
    data["name"] = export_name(data.get("name"))
    records = _records(data["original_json"])
    if not records and data["original_md"].strip():
        raise ValueError("缺少完整聊天恢复数据，未创建会话")
    raw_interaction = data["state"].get("interaction")
    state = persistent_state(data["state"])
    cursor = state["interaction"].get("judged_until")
    if isinstance(raw_interaction, dict) and raw_interaction.get("distance") in ("near", "far"):
        if (cursor is None and records) or (cursor is not None and not verify_cursor(records, cursor)):
            # 距离有效但游标缺失或因截断/替换无法核对时，保留原距离并重新定界到当前归档末尾。
            state["interaction"]["judged_until"] = make_cursor(records, len(records))
    data["state"] = state
    return data


def _remove_imported_session(character, session):
    """文件写入失败时，仅回收本次新建会话；编号不回退。"""
    from backend.llms import llms_main
    from backend.memory import chromadb_init
    character.sessions.pop(session.session_id, None)
    # 仅处理 ChatSession.create 本次可能创建的三套集合。
    from backend.chat.get_character import load_settings
    embedding = (load_settings(character.english_name) or {}).get("embedding") or {}
    if embedding.get("enabled") and embedding.get("provider") and embedding.get("model"):
        import chromadb
        client_dir = chromadb_init.get_chroma_client_dir(character.english_name)
        if not (client_dir / "chroma.sqlite3").is_file():
            raise RuntimeError("新会话记忆库缺失，未自动创建")
        client = chromadb.PersistentClient(path=str(client_dir))
        existing = {entry.name if hasattr(entry, "name") else str(entry) for entry in client.list_collections()}
        for kind in ("original", "digest", "dream"):
            name = chromadb_init.session_collection_name(kind, session.session_id)
            if name in existing:
                client.delete_collection(name)
    directory = session_path(llms_main.CHARACTERS_DIR, character.english_name, session.session_id)
    shutil.rmtree(directory)


def import_session(character, content):
    """在所选角色下新建会话，还原归档、状态、总结边界并重建独立记忆。"""
    from backend.chat.session import write_json
    from backend.llms import llms_main
    from backend.chat.get_character import load_settings
    data = parse_session_export(content)
    with character.operation_lock:
        session = character.new_chat(data["name"])
        try:
            original_md, original_json, digest_md = HistoryMemory._get_paths(character.english_name, session.session_id)
            for path, key in ((original_md, "original_md"), (original_json, "original_json"), (digest_md, "digest_md")):
                path.write_bytes(data[key].encode("utf-8"))
            directory = session_path(llms_main.CHARACTERS_DIR, character.english_name, session.session_id)
            write_json(directory / "state.json", data["state"])
            restored = ChatSession.load(character, session.session_id)
            character.sessions[session.session_id] = restored
        except Exception:
            try:
                _remove_imported_session(character, session)
            except Exception as cleanup_error:
                raise RuntimeError("导入失败，新会话残留未完全清理；原有会话未覆盖，请检查后重试") from cleanup_error
            raise
        warning = ""
        embedding = (load_settings(character.english_name) or {}).get("embedding") or {}
        if embedding.get("enabled"):
            try:
                from backend.memory.rebuild import rebuild_memory
                rebuild_memory(restored)
            except Exception:
                warning = "聊天记录、摘要和状态已导入，但记忆向量未完成；请检查记忆模型后对新会话重置记忆库。"
        else:
            warning = "聊天记录、摘要和状态已导入；当前角色未启用记忆模型，暂不提供向量回忆。"
        return {"session": restored.info, "warning": warning}
