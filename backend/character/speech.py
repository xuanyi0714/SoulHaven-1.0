"""角色可见正文的语音合成与每会话 50 条自动朗读缓存；不改写历史或记忆库。"""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import threading
import time
import uuid
import wave

from backend.chat.session import session_path
from backend.tts_llms.common import wav_audio

CACHE_LIMIT = 50
MAX_AUDIO_BYTES = 64 * 1024 * 1024
_KEY = re.compile(r"^[a-f0-9]{64}$")
_locks = {}
_guard = threading.Lock()


def session_directory(session):
    from backend.llms import llms_main
    path = session_path(llms_main.CHARACTERS_DIR, session.english_name, session.session_id)
    if not path.is_dir():
        raise FileNotFoundError("会话不存在")
    cache = path / "audio_cache"
    if cache.is_symlink() or cache.resolve().parent != path.resolve():
        raise ValueError("语音缓存路径无效")
    return cache


@contextmanager
def speech_lock(session):
    path = session_directory(session)
    with _guard:
        lock = _locks.setdefault(str(path), threading.RLock())
    with lock:
        yield


def available(session):
    return session.tts_llm is not None and isinstance(session.tts_voice, str) and bool(session.tts_voice.strip())


def speech_text(content):
    """与聊天正文展示一致地提取旧 JSON/工具回复，不朗读思考或隐藏字段。"""
    from backend.chat.record_reply import visible_reply
    text = visible_reply({"role": "assistant", "content": content})
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            payload = json.loads(text[start:end + 1])
            if isinstance(payload, dict):
                if not isinstance(payload.get("content"), str) and set(payload) & {"tool", "reasoning_content", "hidden_action", "immediate_thought"}:
                    raise ValueError("该记录没有可朗读的正文")
                if isinstance(payload.get("content"), str):
                    text = payload["content"]
        except json.JSONDecodeError:
            pass
    text = visible_reply({"role": "assistant", "content": text}).rsplit("# 最终回复", 1)[-1].strip()
    if not text or len(text) > 20000:
        raise ValueError("可朗读正文须为 1–20000 字")
    return text


def binding_signature(session):
    model = session.tts_llm.tts_model
    values = [type(model).__module__, type(model).__name__, model.model, model.api_key,
              getattr(model, "base_url", ""), getattr(model, "protocol", ""), session.tts_voice,
              getattr(model, "synthesis", {})]
    # Key 只参与不可逆指纹，不写入缓存、接口或日志。
    return sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _owned(path):
    return not path.is_symlink() and path.is_file() and bool(_KEY.fullmatch(path.stem)) and path.suffix in {".json", ".wav"}


def clear_cache(session):
    """仅删除当前会话缓存命名空间内的文件；不操作原始归档或其他会话。"""
    with speech_lock(session):
        directory = session_directory(session)
        if not directory.exists():
            return
        for path in directory.iterdir():
            if _owned(path):
                path.unlink()
        if not any(directory.iterdir()):
            directory.rmdir()


def _read_cache(directory, key):
    metadata, audio = directory / (key + ".json"), directory / (key + ".wav")
    try:
        if not _owned(metadata) or not _owned(audio) or metadata.stat().st_size > 4096 or not 0 < audio.stat().st_size <= MAX_AUDIO_BYTES:
            return None
        record = json.loads(metadata.read_text(encoding="utf-8"))
        if record.get("key") != key or record.get("mode") != "auto" or type(record.get("created_ns")) is not int:
            return None
        return wav_audio(audio.read_bytes())
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
        return None


def _write_cache(directory, key, audio, message_id, text_hash, signature):
    directory.mkdir(exist_ok=True)
    record = {"key": key, "mode": "auto", "message_id": message_id, "text_hash": text_hash,
              "binding_hash": signature, "created_ns": time.time_ns()}
    temporary = directory / ("." + uuid.uuid4().hex + ".tmp")
    try:
        for extension, content in [("wav", audio), ("json", (json.dumps(record) + "\n").encode())]:
            target = directory / (key + "." + extension)
            if target.is_symlink():
                raise ValueError("语音缓存路径无效")
            temporary.write_bytes(content)
            temporary.replace(target)
        entries = []
        for metadata in directory.glob("*.json"):
            if not _owned(metadata) or metadata.stat().st_size > 4096:
                continue
            try:
                saved = json.loads(metadata.read_text(encoding="utf-8"))
                if saved.get("mode") == "auto" and type(saved.get("created_ns")) is int:
                    entries.append((saved["created_ns"], metadata.stem))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        for _, expired in sorted(entries)[:-CACHE_LIMIT]:
            for extension in ("json", "wav"):
                path = directory / (expired + "." + extension)
                if _owned(path):
                    path.unlink()
    finally:
        temporary.unlink(missing_ok=True)


def _synthesize(session, text):
    """按句切分长正文，兼容单次较短的提供商限制，再无损连接 WAV。"""
    parts = []
    while text:
        end = min(500, len(text))
        if len(text) > end:
            boundaries = list(re.finditer(r"[。！？!?；;\n]", text[:end]))
            if boundaries and boundaries[-1].end() >= 150:
                end = boundaries[-1].end()
        parts.append(text[:end]); text = text[end:]
    frames, parameters, size = [], None, 0
    for part in parts:
        if not part.strip():
            continue
        raw = session.tts_llm.invoke(part, session.tts_voice)
        if not isinstance(raw, bytes) or len(raw) > MAX_AUDIO_BYTES:
            raise RuntimeError("语音返回无效")
        raw = wav_audio(raw)
        with wave.open(BytesIO(raw), "rb") as source:
            current = (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype(), source.getcompname())
            if parameters is not None and parameters != current:
                raise RuntimeError("分段音频格式不一致")
            parameters = current
            frame = source.readframes(source.getnframes()); size += len(frame)
            if size > MAX_AUDIO_BYTES:
                raise RuntimeError("语音音频过大")
            frames.append(frame)
    output = BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(parameters[0]); target.setsampwidth(parameters[1]); target.setframerate(parameters[2])
        target.writeframes(b"".join(frames))
    return output.getvalue()


def generate_speech(session, message_id, content, mode):
    """两种朗读先查缓存；仅自动朗读写缓存，命中不改变生成顺序。"""
    if mode not in {"auto", "manual"} or not isinstance(message_id, str) or not _KEY.fullmatch(message_id):
        raise ValueError("朗读参数无效")
    if not available(session):
        raise ValueError("该角色尚未绑定可用声音")
    text = speech_text(content)
    signature = binding_signature(session)
    text_hash = sha256(text.encode()).hexdigest()
    key = sha256(json.dumps([message_id, text_hash, signature]).encode()).hexdigest()
    with speech_lock(session):
        directory = session_directory(session)
        cached = _read_cache(directory, key)
        if cached is not None:
            return cached, "hit"
        audio = _synthesize(session, text)
        if mode == "auto":
            try:
                _write_cache(directory, key, audio, message_id, text_hash, signature)
            except (OSError, ValueError):
                return audio, "write-failed"
            return audio, "stored"
        return audio, "temporary"
