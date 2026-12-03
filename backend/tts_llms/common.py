"""HTTP、参考音频和返回音频校验；不记录密钥或提供商原始错误正文。"""

import base64
import binascii
from io import BytesIO
import math
from pathlib import Path
import re
import wave

import requests

from backend.TTS.aliyun import AliyunTTS

PREVIEW_TEXT = "你好，我是你创建的专属声音"
MAX_AUDIO_BYTES = 10 * 1024 * 1024


def text(value, name, limit=None):
    if not isinstance(value, str) or not value.strip() or (limit and len(value.strip()) > limit):
        raise ValueError(f"{name} 必须是有效的非空字符串" + (f"（最多 {limit} 字）" if limit else ""))
    return value.strip()


def prefix_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{1,10}", value):
        raise ValueError("音色标识须为 1–10 位英文字母或数字")
    return value


def reference_audio(audio, allowed=("wav", "mp3", "m4a")):
    """只读取本地文件或 Data URI；不代用户下载未知远程音频。"""
    mime_formats = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a"}
    if isinstance(audio, str) and audio.startswith("data:"):
        if len(audio) > (MAX_AUDIO_BYTES + 2) // 3 * 4 + 128:
            raise ValueError("参考音频不能超过 10MB")
        match = re.fullmatch(r"data:([^;,]+);base64,(.+)", audio, re.DOTALL)
        if not match or match[1] not in mime_formats:
            raise ValueError("参考音频 Data URI 格式无效")
        extension = mime_formats[match[1]]
        try:
            content = base64.b64decode(match[2], validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("参考音频 Base64 无效") from None
    else:
        if not isinstance(audio, (str, Path)) or (isinstance(audio, str) and "://" in audio):
            raise ValueError("此提供商请使用本地参考音频或 Data URI")
        path = Path(audio)
        extension = path.suffix.lower().lstrip(".")
        if not path.is_file() or path.stat().st_size > MAX_AUDIO_BYTES:
            raise ValueError("参考音频不存在或超过 10MB")
        content = path.read_bytes()
    if extension not in allowed:
        raise ValueError("此提供商参考音频仅支持 " + " / ".join(allowed).upper())
    if not content or len(content) > MAX_AUDIO_BYTES:
        raise ValueError("参考音频不能为空，且不能超过 10MB")
    return content, extension


def wav_audio(audio):
    """拒绝 JSON 错误、空音频与截断 WAV；沿用受限的流式 WAV 长度修复。"""
    audio = AliyunTTS._normalize_wav(audio)
    try:
        if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
            raise ValueError
        with wave.open(BytesIO(audio), "rb") as source:
            expected = source.getnframes() * source.getnchannels() * source.getsampwidth()
            if not expected or len(source.readframes(source.getnframes())) != expected:
                raise ValueError
    except (wave.Error, EOFError, ValueError):
        raise RuntimeError("语音服务返回的 WAV 音频无效或不完整") from None
    return audio


def pcm_wav(audio, rate=24000):
    if not audio or len(audio) % 2:
        raise RuntimeError("语音服务返回的 PCM 音频无效或不完整")
    output = BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(audio)
    return output.getvalue()


def save_audio(audio, output_path=None):
    if output_path is not None:
        Path(output_path).write_bytes(audio)
    return audio


def tuning_options(values, specs):
    """只接受当前提供商明确支持的有限数值范围。"""
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise ValueError("tts.synthesis 必须是调音配置对象")
    if values.keys() - specs.keys():
        raise ValueError("当前提供商不支持所填调音参数")
    result = {}
    for key, value in values.items():
        low, high, default, step, label = specs[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{label} 须在 {low} 到 {high} 之间")
        if step == 1 and int(value) != value:
            raise ValueError(f"{label} 须为整数")
        result[key] = value
    return result


class HTTPVoiceProvider:
    """六方法协议的公共部分；默认不假装提供音色设计或管理能力。"""

    display_name = "TTS"
    base_url = ""
    tuning = {}

    def __init__(self, model, api_key, *, synthesis=None):
        self.model = text(model, "TTS model", 128)
        self.api_key = text(api_key, "TTS api_key", 4096)
        if any(not 33 <= ord(char) <= 126 for char in self.api_key):
            raise ValueError("TTS api_key 格式无效")
        self.synthesis = tuning_options(synthesis, self.tuning)

    def headers(self):
        return {"Authorization": "Bearer " + self.api_key}

    def request(self, method, path, **kwargs):
        try:
            response = requests.request(method, self.base_url + path, headers=self.headers(), timeout=(10, 120), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise RuntimeError(self.display_name + "请求失败，请检查网络或稍后重试") from None
        if not 200 <= response.status_code < 300:
            status = response.status_code
            response.close()
            hint = {401: "，请检查此服务的 API Key", 403: "，请检查权限或实名认证", 429: "，请求过多或额度不足"}.get(status, "")
            raise RuntimeError(f"{self.display_name}接口失败（HTTP {status}）{hint}")
        return response

    def json(self, method, path, **kwargs):
        with self.request(method, path, **kwargs) as response:
            try:
                result = response.json()
            except ValueError:
                raise RuntimeError(self.display_name + "返回非 JSON 响应") from None
        if not isinstance(result, dict):
            raise RuntimeError(self.display_name + "返回的数据不是对象")
        if result.get("error") or result.get("code") not in (None, 0, 200, 20000000):
            raise RuntimeError(self.display_name + "服务拒绝了请求，请核对模型、权限与参数")
        return result

    def options(self, overrides):
        return tuning_options({**self.synthesis, **overrides}, self.tuning)

    def unsupported(self, action):
        raise ValueError(f"{self.display_name}当前接入不支持{action}")

    def show(self):
        self.unsupported("查询账号全部自定义音色，请在服务商控制台管理")

    def delete(self, voice_id):
        self.unsupported("通过此 API Key 删除云端音色，请在服务商控制台管理")

    def delete_all(self):
        # 先获取完整快照；列表失败时绝不执行部分删除。
        items = self.show()
        identifiers = list(dict.fromkeys(text(item.get("voice_id"), "voice_id") for item in items))
        result = {"deleted": [], "failed": []}
        for identifier in identifiers:
            try:
                self.delete(identifier)
                result["deleted"].append(identifier)
            except (ValueError, RuntimeError) as exc:
                result["failed"].append({"voice_id": identifier, "error": str(exc)})
        return result

    def design_with_text(self, voice_prompt, preview_text=PREVIEW_TEXT, prefix="soulhaven", **kwargs):
        self.unsupported("文字描述创建音色")

    def clone_with_audio(self, audio, prefix="soulhaven", **kwargs):
        self.unsupported("声音克隆")
