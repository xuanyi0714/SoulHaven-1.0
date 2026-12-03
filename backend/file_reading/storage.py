"""按角色与会话隔离暂存附件；文件名仅用于展示，磁盘路径使用随机 ID。"""

import json
import hashlib
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.chat.session import session_path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEMP_ROOT = Path(__file__).resolve().parent / "temp"
PERSISTENT_ROOT = PROJECT_ROOT / "uploads"
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_SESSION_FILES = 10
_STORAGE_LOCK = threading.RLock()


class UploadLimitError(ValueError):
    """文件大小或会话附件数量超过限制。"""


class AttachmentSelectionError(ValueError):
    """请求选择了无效、重复或不属于当前会话的附件。"""


class UploadStorage:
    """接收带编号的附件；成功回复后持久保存已发送文件，不改动聊天资料。"""

    def __init__(self, temporary_root=TEMP_ROOT, persistent_root=PERSISTENT_ROOT, characters_root=None):
        if characters_root is None:
            from backend.llms.llms_main import CHARACTERS_DIR
            characters_root = CHARACTERS_DIR
        self.temporary_root = Path(temporary_root).resolve()
        self.persistent_root = Path(persistent_root).resolve()
        self.characters_root = Path(characters_root).resolve()
        self.temporary_root.mkdir(parents=True, exist_ok=True)
        self.persistent_root.mkdir(parents=True, exist_ok=True)

    def _folder(self, upload_id):
        if not isinstance(upload_id, str) or not re.fullmatch(r"[0-9a-f]{32}", upload_id):
            raise FileNotFoundError("附件不存在")
        folder = self.temporary_root / upload_id
        if folder.is_symlink() or folder.resolve().parent != self.temporary_root:
            raise FileNotFoundError("附件不存在")
        return folder

    def _metadata(self, folder):
        metadata_path = folder / "metadata.json"
        content_path = folder / "content.bin"
        if metadata_path.is_symlink() or content_path.is_symlink():
            raise FileNotFoundError("附件不存在")
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("id") != folder.name or not content_path.is_file():
            raise ValueError("附件信息不完整")
        return data

    @staticmethod
    def public_metadata(data):
        result = {key: data[key] for key in ("id", "label", "name", "size", "content_type", "created_at", "status")}
        result["channel"] = data.get("channel") if data.get("channel") in ("up", "down") else "down"
        return result

    def _write_metadata(self, folder, data):
        temporary = folder / ("metadata-" + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(folder / "metadata.json")
        finally:
            temporary.unlink(missing_ok=True)

    def list_files(self, english_name, session_id):
        with _STORAGE_LOCK:
            files = []
            for folder in self.temporary_root.iterdir():
                if not re.fullmatch(r"[0-9a-f]{32}", folder.name) or not folder.is_dir():
                    continue
                try:
                    data = self._metadata(self._folder(folder.name))
                    if data.get("english_name") == english_name and data.get("session_id") == session_id:
                        if data.get("status") in {"temporary", "unrecognized"}:
                            files.append(data)
                except (OSError, ValueError, KeyError):
                    continue
            files.sort(key=lambda item: (item["created_at"], item["id"]))
            used = {item.get("label") for item in files if re.fullmatch(r"[A-Z]", str(item.get("label", "")))}
            for item in files:
                if not re.fullmatch(r"[A-Z]", str(item.get("label", ""))):
                    item["label"] = next(letter for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if letter not in used)
                    used.add(item["label"])
                    self._write_metadata(self._folder(item["id"]), item)
            return [self.public_metadata(item) for item in files]

    def save(self, stream, filename, content_type, english_name, session_id, channel="down"):
        if channel not in ("up", "down"):
            raise ValueError("channel 必须是 up 或 down")
        name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name or name in {".", ".."} or len(name) > 255 or any(ord(char) < 32 or ord(char) == 127 for char in name):
            raise ValueError("文件名为空或过长，请更换文件名后重试")
        with _STORAGE_LOCK:
            existing = self.list_files(english_name, session_id)
            if len(existing) >= MAX_SESSION_FILES:
                raise UploadLimitError("每个会话最多暂存 10 个文件，请先移除部分附件")
            upload_id = uuid.uuid4().hex
            folder = self._folder(upload_id)
            folder.mkdir(exist_ok=False)
            try:
                size = 0
                with (folder / "content.bin").open("xb") as destination:
                    while chunk := stream.read(64 * 1024):
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            raise UploadLimitError("单个文件不能超过 20MB")
                        destination.write(chunk)
                data = {
                    "id": upload_id, "name": name, "size": size,
                    "label": next(letter for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if letter not in {item["label"] for item in existing}),
                    "content_type": str(content_type or "application/octet-stream")[:255],
                    "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="microseconds"),
                    "status": "temporary", "english_name": english_name, "session_id": session_id,
                    "channel": channel,
                }
                with (folder / "metadata.json").open("x", encoding="utf-8") as metadata:
                    json.dump(data, metadata, ensure_ascii=False)
                return self.public_metadata(data)
            except BaseException:
                shutil.rmtree(folder)
                raise

    def delete(self, upload_id, english_name, session_id):
        with _STORAGE_LOCK:
            folder = self._folder(upload_id)
            try:
                data = self._metadata(folder)
                if data.get("english_name") != english_name or data.get("session_id") != session_id:
                    raise FileNotFoundError("附件不存在")
            except (ValueError, KeyError) as exc:
                raise FileNotFoundError("附件不存在") from exc
            shutil.rmtree(folder)

    def read_pending(self, english_name, session_id, upload_ids=None):
        """只快照当前会话；显式 ID 允许重新尝试之前未识别的文件。"""
        with _STORAGE_LOCK:
            files = self.list_files(english_name, session_id)
            if upload_ids is None:
                files = [item for item in files if item["status"] == "temporary"]
            else:
                validate_upload_ids(upload_ids)
                by_id = {item["id"]: item for item in files}
                if any(upload_id not in by_id for upload_id in upload_ids):
                    raise AttachmentSelectionError("附件不存在、已发送或不属于当前会话，请刷新附件列表")
                files = [by_id[upload_id] for upload_id in upload_ids]
            snapshots = []
            for item in files:
                folder = self._folder(item["id"])
                with (folder / "content.bin").open("rb") as stream:
                    content = stream.read(MAX_FILE_BYTES + 1)
                if len(content) > MAX_FILE_BYTES or len(content) != item["size"]:
                    raise ValueError("附件不完整或已被修改，请重新上传")
                snapshots.append({**item, "data": content})
            return snapshots

    def _session_upload_root(self, english_name, session_id):
        directory = session_path(self.characters_root, english_name, session_id)
        if not directory.is_dir() or not (directory / "info.json").is_file():
            raise FileNotFoundError("附件所属会话不存在")
        uploads = directory / "uploads"
        if uploads.is_symlink() or uploads.resolve().parent != directory.resolve():
            raise ValueError("会话附件目录无效")
        uploads.mkdir(exist_ok=True)
        return uploads

    @staticmethod
    def _content_hash(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def _publish_copy(self, source, parent, data):
        """先复制到目标目录的临时子目录，再发布；已有副本仅校验，绝不覆盖。"""
        target = parent / data["id"]
        if target.is_symlink() or target.resolve().parent != parent.resolve():
            raise ValueError("附件副本路径无效")
        if target.exists():
            if self._metadata(target) != data or self._content_hash(target / "content.bin") != self._content_hash(source / "content.bin"):
                raise FileExistsError("已存在不同的附件副本")
            return
        staging = parent / ("." + data["id"] + "-" + uuid.uuid4().hex + ".tmp")
        staging.mkdir(exist_ok=False)
        try:
            shutil.copyfile(source / "content.bin", staging / "content.bin")
            self._write_metadata(staging, data)
            staging.rename(target)
        finally:
            if staging.exists():
                if staging.is_symlink() or staging.resolve().parent != parent.resolve():
                    raise ValueError("附件临时副本路径无效")
                shutil.rmtree(staging)

    def finish_turn(self, english_name, session_id, accepted, rejected):
        """首条回复归档成功后保存全局及会话两份；未识别文件留在临时目录。"""
        warnings = []
        with _STORAGE_LOCK:
            for item, status in [(item, "sent") for item in accepted] + [(item, "unrecognized") for item in rejected]:
                try:
                    folder = self._folder(item["id"])
                    data = self._metadata(folder)
                    if data.get("english_name") != english_name or data.get("session_id") != session_id:
                        raise ValueError("附件归属不一致")
                    data["status"] = status
                    self._write_metadata(folder, data)
                    if status == "sent":
                        session_uploads = self._session_upload_root(english_name, session_id)
                        self._publish_copy(folder, self.persistent_root, data)
                        self._publish_copy(folder, session_uploads, data)
                        shutil.rmtree(folder)
                except (OSError, ValueError):
                    warnings.append("附件 " + item["label"] + " 的全局或会话副本保存失败；临时文件已保留，请勿重复发送。")
        return warnings


def validate_upload_ids(upload_ids):
    if not isinstance(upload_ids, list) or len(upload_ids) > MAX_SESSION_FILES or any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value) for value in upload_ids
    ) or len(set(upload_ids)) != len(upload_ids):
        raise AttachmentSelectionError("attachment_ids 必须是不重复的附件 ID 数组，最多 10 个")
