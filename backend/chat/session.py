"""独立会话、按需恢复和旧单会话目录迁移；角色资料与世界观始终共用。"""

import json
import re
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
SESSION_ID = re.compile(r"^(?:default|[1-9][0-9]{0,17})$")
LEGACY_NAMES = ("history", "state.json", "inner_voice", "favorability_change")


def validate_session_id(value):
    if not isinstance(value, str) or not SESSION_ID.fullmatch(value):
        raise ValueError("会话 ID 无效")
    return value


def session_path(root, english_name, session_id="default"):
    """统一会话路径，不创建目录；拒绝路径穿越和目录链接。"""
    validate_session_id(session_id)
    if not isinstance(english_name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", english_name):
        raise ValueError("角色英文名无效")
    root = Path(root).resolve()
    role = root / english_name
    path = role / session_id
    if role.is_symlink() or role.resolve().parent != root or path.is_symlink() or path.resolve().parent != role.resolve():
        raise ValueError("会话路径无效")
    # 历史和记录目录不能借助链接跳出会话。
    for relative in ("history", "history/original", "history/digest", "state.json", "info.json", "inner_voice", "favorability_change", "dreams", "uploads", "phone", "phone/wallpaper.png"):
        entry = path / relative
        if entry.is_symlink() or not entry.resolve().is_relative_to(path.resolve()):
            raise ValueError("会话文件路径无效")
    return path


def write_json(path, data):
    if path.is_symlink():
        raise ValueError("会话元数据不能是链接")
    temporary = path.with_name("." + path.name + "-" + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_info(path):
    if path.is_symlink():
        raise ValueError("会话信息路径无效")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("id") != path.parent.name
            or not isinstance(data.get("description"), str) or not data["description"].strip()
            or len(data["description"]) > 100 or not isinstance(data.get("created_at"), str)):
        raise ValueError("会话信息损坏")
    validate_session_id(data["id"])
    datetime.fromisoformat(data["created_at"])
    return {key: data[key] for key in ("id", "description", "created_at")}


def migrate_default(character):
    """首次访问角色时迁移。冲突不覆盖，迁移中断可按清单继续。"""
    from backend.llms.llms_main import CHARACTERS_DIR
    directory = session_path(CHARACTERS_DIR, character.english_name)
    role = directory.parent
    if not role.is_dir():
        raise FileNotFoundError("角色目录不存在")
    journal = role / ".session-migration.json"
    legacy = [name for name in LEGACY_NAMES if (role / name).exists()]
    if journal.is_symlink():
        raise ValueError("迁移清单路径无效")
    if not journal.exists():
        if (directory / "info.json").exists():
            if legacy:
                raise ValueError("新旧会话目录同时存在，请先处理冲突；未覆盖任何文件")
            return
        if directory.exists():
            raise ValueError("默认会话目录不完整；未覆盖任何文件")
        for name in legacy:
            source = role / name
            if source.is_symlink() or source.resolve().parent != role.resolve():
                raise ValueError("旧历史路径无效")
        write_json(journal, {"entries": legacy})
    plan = json.loads(journal.read_text(encoding="utf-8"))
    entries = plan.get("entries") if isinstance(plan, dict) else None
    if not isinstance(entries, list) or any(name not in LEGACY_NAMES for name in entries):
        raise ValueError("迁移清单损坏")
    # 移动前检查全部目标，避免遇到冲突后留下新的部分迁移。
    for name in entries:
        source, target = role / name, directory / name
        if source.is_symlink() or target.is_symlink() or (source.exists() and target.exists()):
            raise ValueError("旧历史迁移冲突；未覆盖文件")
        if not source.exists() and not target.exists():
            raise ValueError("迁移源文件缺失，未补建空文件")
    directory.mkdir(exist_ok=True)
    for name in entries:
        source, target = role / name, directory / name
        if source.exists():
            source.rename(target)
    session = ChatSession(character, "default")
    from backend.memory.sum_up_history import HistoryMemory
    from backend.character.state import load_state, save_state
    from backend.character.records import folders
    HistoryMemory.initialize_character_history(session, preserve_existing=True)
    session.state = load_state(CHARACTERS_DIR, character.english_name, "default")
    if not (directory / "state.json").exists():
        save_state(CHARACTERS_DIR, character.english_name, session.state, "default")
    folders(CHARACTERS_DIR, character.english_name, "default")
    description_stat = (role / "description.json").stat()
    created = datetime.fromtimestamp(getattr(description_stat, "st_birthtime", description_stat.st_mtime), BEIJING).isoformat(timespec="seconds")
    write_json(directory / "info.json", {"id": "default", "description": "默认对话", "created_at": created})
    journal.unlink()


class ChatSession:
    """只在本对象保存 messages/state；只读共用属性委托给所属 Character。"""

    def __init__(self, character, session_id, info=None):
        from backend.character.state import default_state
        self.character = character
        self.session_id = validate_session_id(session_id)
        self.info = info
        self.state = default_state()
        self._deep_thinking = True
        self.messages = [
            {"role": "system", "content": character.system_prompt},
            {"role": "assistant", "content": character.opening_line, "channel": "down"},
        ]

    def __getattr__(self, name):
        # copy.copy() 在重建实例时可能询问特殊属性，此时还没有 character。
        if name.startswith("_") or "character" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self.character, name)

    @property
    def status(self):
        return self.state

    @property
    def id(self):
        return self.session_id

    @property
    def llm(self):
        self.character.ensure_models()
        return self.character.llm

    @property
    def em_llm(self):
        self.character.ensure_models()
        return self.character.em_llm

    def invoke(self, messages, deep_thinking=None):
        self.character.ensure_models()
        thinking = self._deep_thinking if deep_thinking is None else deep_thinking
        return self.character.invoke(messages, thinking, state=self.state, render_channels=True)

    def invoke_stream(self, messages, emit):
        self.character.ensure_models()
        return self.character.invoke_stream(messages, emit, deep_thinking=self._deep_thinking, state=self.state, render_channels=True)

    @classmethod
    def create(cls, character, session_id, description):
        from backend.llms.llms_main import CHARACTERS_DIR
        from backend.memory.sum_up_history import HistoryMemory
        from backend.character.state import save_state
        from backend.character.records import folders
        from backend.memory.chromadb_init import init_session_collections
        if not isinstance(description, str) or not description.strip() or len(description.strip()) > 100:
            raise ValueError("会话名称须为 1–100 个字符")
        directory = session_path(CHARACTERS_DIR, character.english_name, session_id)
        directory.mkdir()  # 不覆盖已有会话。
        info = {"id": session_id, "description": description.strip(), "created_at": datetime.now(BEIJING).isoformat(timespec="seconds")}
        session = cls(character, session_id, info)
        created_collections = None
        try:
            HistoryMemory.initialize_character_history(session)
            save_state(CHARACTERS_DIR, character.english_name, session.state, session_id)
            folders(CHARACTERS_DIR, character.english_name, session_id)
            (directory / "dreams").mkdir()
            # 配置启用时建集合，无需发出模型或 Embedding 请求。
            from backend.chat.get_character import load_settings
            embedding = (load_settings(character.english_name) or {}).get("embedding") or {}
            if embedding.get("enabled") and embedding.get("provider") and embedding.get("model"):
                created_collections = init_session_collections(character.english_name, session_id)
            write_json(directory / "info.json", info)  # 完整创建后才对列表可见。
        except Exception:
            if created_collections is not None:
                client, names = created_collections
                for name in names:
                    client.delete_collection(name)
            shutil.rmtree(directory)
            raise
        return session

    @classmethod
    def load(cls, character, session_id):
        from backend.llms.llms_main import CHARACTERS_DIR
        from backend.character.state import persistent_state
        from backend.memory.sum_up_history import HistoryMemory
        directory = session_path(CHARACTERS_DIR, character.english_name, session_id)
        info = read_info(directory / "info.json")
        for relative in ("state.json", "history/original/original.json", "history/original/original.md", "history/digest/digest.md"):
            path = directory / relative
            if path.is_symlink() or not path.is_file():
                raise ValueError("会话文件缺失或路径无效，未自动创建")
        session = cls(character, session_id, info)
        saved_state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
        if not isinstance(saved_state, dict):
            raise ValueError("会话状态损坏，原文件已保留")
        session.state = persistent_state(saved_state)
        if not HistoryMemory.load_messages(session):
            if (directory / "history/original/original.json").stat().st_size:
                raise ValueError("会话历史无法恢复，原文件已保留")
        return session


def list_sessions(character):
    from backend.llms.llms_main import CHARACTERS_DIR
    with character.operation_lock:
        migrate_default(character)
        role = session_path(CHARACTERS_DIR, character.english_name).parent
        result = []
        for directory in role.iterdir():
            if SESSION_ID.fullmatch(directory.name):
                path = session_path(CHARACTERS_DIR, character.english_name, directory.name)
                if path.is_dir():
                    result.append(read_info(path / "info.json"))
        return sorted(result, key=lambda item: 0 if item["id"] == "default" else int(item["id"]))


def migrate_dream_storage(character, session_id):
    """旧会话的显式兼容升级；只添加梦境目录/集合，不修复缺失对话库。"""
    from backend.llms.llms_main import CHARACTERS_DIR
    from backend.chat.get_character import load_settings
    from backend.memory.chromadb_init import get_chroma_client_dir, session_collection_name
    directory = session_path(CHARACTERS_DIR, character.english_name, session_id)
    read_info(directory / "info.json")
    (directory / "dreams").mkdir(exist_ok=True)
    embedding = (load_settings(character.english_name) or {}).get("embedding") or {}
    client_dir = get_chroma_client_dir(character.english_name)
    if not embedding.get("enabled") or not (client_dir / "chroma.sqlite3").is_file():
        return
    import chromadb
    client = chromadb.PersistentClient(path=str(client_dir))
    existing = {entry.name if hasattr(entry, "name") else str(entry) for entry in client.list_collections()}
    name = session_collection_name("dream", session_id)
    required = {session_collection_name(kind, session_id) for kind in ("original", "digest")}
    if name not in existing and required.issubset(existing):
        client.create_collection(name=name, embedding_function=None, metadata={"session_id": session_id, "memory_type": "dream"})


def new_session(character, description):
    from backend.llms.llms_main import CHARACTERS_DIR
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 100:
        raise ValueError("会话名称须为 1–100 个字符")
    with character.operation_lock:
        list_sessions(character)
        role = session_path(CHARACTERS_DIR, character.english_name).parent
        counter_path = role / "sessions.json"
        if counter_path.is_symlink():
            raise ValueError("会话计数文件路径无效")
        counter = json.loads(counter_path.read_text(encoding="utf-8")) if counter_path.exists() else {}
        if not isinstance(counter, dict):
            raise ValueError("会话编号记录损坏")
        previous = counter.get("next_session_id", 1)
        if type(previous) is not int or previous < 1:
            raise ValueError("会话编号记录损坏")
        # 包括不完整目录在内都不重复使用编号。
        used = [int(path.name) for path in role.iterdir() if path.name.isascii() and path.name.isdigit()]
        number = max(previous, max(used, default=0) + 1)
        validate_session_id(str(number))
        write_json(counter_path, dict(counter, next_session_id=number + 1))
        session = ChatSession.create(character, str(number), description)
        character.sessions[session.session_id] = session
        return session
