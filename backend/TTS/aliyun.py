"""阿里云百炼 HTTP TTS、文字音色设计与 voice-enrollment 音色克隆。

按 study 中的声音脚本封装，默认使用北京地域。Qwen-Audio-TTS 使用
SpeechSynthesizer 接口，旧 Qwen3-TTS 使用 multimodal-generation 接口。
文字设计的音色绑定到创建时的 model，后续合成须使用同一模型。
"""

import base64
import binascii
import re
import struct
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests


class AliyunTTS:
    """保存模型名和 API Key；构造时不发请求、不读写角色配置。

    使用示例：
        tts = AliyunTTS(model="qwen-audio-3.1-tts-flash", api_key=key)
        result = tts.design_with_text("温柔自然的年轻女性，语气平稳，咬字清楚")
        audio = tts.invoke("你好，欢迎来到灵栖。", result["voice_id"])

    show/delete/delete_all 面向此 Key 可访问的全部 voice-enrollment
    自定义音色，不按当前模型筛选；不包含系统预置音色。
    """

    base_url = "https://dashscope.aliyuncs.com/api/v1/services"
    customization_path = "/audio/tts/customization"
    default_preview_text = "你好，欢迎来到我的声音世界，希望我的声音能陪你度过美好的一天。"

    def __init__(self, model: str, api_key: str) -> None:
        """与 llms 一样接收 model、api_key，服务地址由类内置。"""
        self.model = self._text(model, "model")
        self.api_key = self._text(api_key, "api_key")
        if any(not 33 <= ord(char) <= 126 for char in self.api_key):
            raise ValueError("阿里云 TTS 的 api_key 格式无效")

    @staticmethod
    def _text(value: str, name: str) -> str:
        """校验非空文本，不在异常中回显参数值。"""
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"阿里云 TTS 的 {name} 必须是非空字符串")
        return value.strip()

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """提交 JSON 并返回 output；错误不附带密钥、正文或原始响应。"""
        try:
            with requests.post(
                self.base_url + path,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
                timeout=120,
                allow_redirects=False,
            ) as response:
                status = response.status_code
                try:
                    result = response.json()
                except ValueError:
                    raise RuntimeError(f"阿里云 TTS 返回非 JSON 响应（HTTP {status}）") from None
        except requests.RequestException:
            raise RuntimeError("阿里云 TTS 请求失败，请检查网络或稍后重试") from None

        if not isinstance(result, dict):
            raise RuntimeError("阿里云 TTS 返回的 JSON 不是对象")
        if not 200 <= status < 300 or result.get("code") or result.get("status_code") not in (None, 200):
            details = [f"HTTP {status}"]
            for field in ("code", "request_id"):
                value = result.get(field)
                if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
                    # 即使异常服务回显了密钥，也不能通过错误信息泄露。
                    details.append(f"{field}={value.replace(self.api_key, '[REDACTED]')}")
            raise RuntimeError(f"阿里云 TTS 接口失败（{', '.join(details)}）")
        output = result.get("output")
        if not isinstance(output, dict):
            raise RuntimeError("阿里云 TTS 响应缺少有效 output")
        return output

    @staticmethod
    def _decode_audio(data: str) -> bytes:
        """解码服务返回的 Base64 音频，拒绝空内容和损坏数据。"""
        try:
            if not isinstance(data, str):
                raise ValueError
            audio = base64.b64decode(data, validate=True)
            if not audio:
                raise ValueError
        except (ValueError, binascii.Error):
            raise RuntimeError("阿里云 TTS 返回的 Base64 音频无效") from None
        return audio

    @staticmethod
    def _normalize_wav(audio: bytes) -> bytes:
        """修复云端 PCM WAV 的约 2GB 流式占位长度，不重编码音频。

        仅处理 RIFF/data 长度一致指向约 2GB、实际末尾 PCM 完整的情况；
        普通 WAV、其他格式及无法确认的头部保持原样，保留所有前置元数据。
        """
        if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
            return audio
        riff_size = struct.unpack_from("<I", audio, 4)[0]
        if not 0x7FFFF000 <= riff_size <= 0x7FFFFFFF or riff_size <= len(audio) - 8:
            return audio
        offset = 12
        block_align = None
        while offset + 8 <= len(audio):
            tag = audio[offset:offset + 4]
            size = struct.unpack_from("<I", audio, offset + 4)[0]
            start = offset + 8
            if tag == b"fmt " and size >= 16 and start + size <= len(audio):
                encoding, channels, _, _, alignment, bits = struct.unpack_from("<HHIIHH", audio, start)
                if encoding == 1 and channels and bits in (8, 16, 24, 32) and alignment == channels * bits // 8:
                    block_align = alignment
            if tag == b"data":
                actual_size = len(audio) - start
                if (block_align and actual_size > 0 and actual_size % block_align == 0
                        and size > actual_size and riff_size == size + start - 8):
                    fixed = bytearray(audio)
                    struct.pack_into("<I", fixed, 4, len(audio) - 8)
                    struct.pack_into("<I", fixed, offset + 4, actual_size)
                    return bytes(fixed)
                return audio
            if start + size > len(audio):
                return audio
            offset = start + size + (size & 1)
        return audio

    @staticmethod
    def _save_audio(audio: bytes, output_path: str | Path | None) -> None:
        """仅在指定路径时保存；父目录须已存在，同名文件会覆盖。"""
        if output_path is not None:
            Path(output_path).write_bytes(audio)

    def show(self) -> list[dict[str, Any]]:
        """分页取回所有自定义音色，保留 ID、状态、描述和创建时间等字段。

        返回列表供调用方展示，不在后台直接打印。重复 ID 去重；分页异常
        或任何一页失败时抛错，不把不完整结果当成全部音色。
        """
        voices = []
        seen = set()
        page = 0
        while True:
            output = self._post(self.customization_path, {
                "model": "voice-enrollment",
                "input": {"action": "list_voice", "page_index": page, "page_size": 10},
            })
            batch = output.get("voice_list")
            if not isinstance(batch, list):
                raise RuntimeError("阿里云 TTS 响应缺少有效 voice_list")
            added = 0
            for voice in batch:
                if not isinstance(voice, dict) or not isinstance(voice.get("voice_id"), str) or not voice["voice_id"].strip():
                    raise RuntimeError("阿里云 TTS 音色列表包含无效 voice_id")
                if voice["voice_id"] not in seen:
                    voices.append(voice)
                    seen.add(voice["voice_id"])
                    added += 1
            if len(batch) < 10:
                return voices
            if not added:
                raise RuntimeError("阿里云 TTS 音色列表分页重复，无法确认完整列表")
            page += 1

    def delete(self, voice_id: str) -> bool:
        """删除指定自定义音色；成功返回 True，失败抛出异常。"""
        voice_id = self._text(voice_id, "voice_id")
        self._post(self.customization_path, {
            "model": "voice-enrollment",
            "input": {"action": "delete_voice", "voice_id": voice_id},
        })
        return True

    def delete_all(self) -> dict[str, list]:
        """删除 show() 完整快照中的全部自定义音色，不按模型筛选。

        先取完整列表，再逐个删除，避免边删边翻页漏项。返回 deleted ID
        列表及 failed（voice_id/error）列表；单项失败继续处理其他项。
        获取完整列表失败时抛错，尚未执行删除；调用后新建的音色不在快照中。
        """
        voices = self.show()
        deleted = []
        failed = []
        for voice in voices:
            voice_id = voice["voice_id"]
            try:
                self.delete(voice_id)
            except RuntimeError as exc:
                failed.append({"voice_id": voice_id, "error": str(exc)})
            else:
                deleted.append(voice_id)
        return {"deleted": deleted, "failed": failed}

    def design_with_text(
        self,
        voice_prompt: str,
        preview_text: str = default_preview_text,
        prefix: str = "soulhaven",
        *,
        preview_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """文字设计音色，返回含 voice_id、preview_audio 的服务 output。

        voice_prompt 为 1–500 字，preview_text 为 15–200 字，均须中文或
        英文；prefix 为 1–10 位英文字母/数字。target_model 使用 self.model，
        须选择支持 voice-enrollment 设计的模型，如 qwen-audio-3.1-tts-flash。
        可选 preview_path 将预览保存为 WAV。未指定路径时不落盘。
        创建为云端操作，后续预览校验/保存失败不会自动删除已创建的音色。
        """
        voice_prompt = self._text(voice_prompt, "voice_prompt")
        preview_text = self._text(preview_text, "preview_text")
        if len(voice_prompt) > 500:
            raise ValueError("voice_prompt 不能超过 500 字符")
        if not 15 <= len(preview_text) <= 200:
            raise ValueError("preview_text 必须为 15–200 字符")
        if not isinstance(prefix, str) or not re.fullmatch(r"[A-Za-z0-9]{1,10}", prefix):
            raise ValueError("prefix 必须为 1–10 位英文字母或数字")
        output = self._post(self.customization_path, {
            "model": "voice-enrollment",
            "input": {
                "action": "create_voice", "target_model": self.model,
                "voice_prompt": voice_prompt, "preview_text": preview_text, "prefix": prefix,
            },
            "parameters": {"sample_rate": 24000, "response_format": "wav"},
        })
        if not isinstance(output.get("voice_id"), str) or not output["voice_id"].strip():
            raise RuntimeError("阿里云 TTS 设计响应缺少 voice_id，请用 show() 核对云端音色")
        if preview_path is not None:
            preview = output.get("preview_audio")
            if not isinstance(preview, dict):
                raise RuntimeError("音色已创建，但缺少预览音频，请用 show() 核对云端音色")
            try:
                self._save_audio(self._decode_audio(preview.get("data")), preview_path)
            except (RuntimeError, OSError, ValueError):
                raise RuntimeError("音色已创建，但预览解码或保存失败，请用 show() 核对云端音色") from None
        return output

    def invoke(
        self,
        text: str,
        voice: str,
        output_path: str | Path | None = None,
        *,
        language_type: str = "Chinese",
    ) -> bytes:
        """用指定音色合成 WAV，返回音频 bytes，可同时写入 output_path。

        Qwen-Audio-TTS 按 24kHz WAV 请求；旧 Qwen3-TTS 保留脚本中的
        language_type 参数（默认 Chinese）。Qwen-Audio-TTS 语种自动识别，
        不传旧版 language_type。系统音色或自定义 voice_id 均由服务校验；
        自定义音色必须绑定当前 model。仅支持非流式合成；克隆见 clone_with_audio。
        """
        text = self._text(text, "text")
        voice = self._text(voice, "voice")
        language_type = self._text(language_type, "language_type")
        inputs = {"text": text, "voice": voice}
        if self.model.startswith("qwen-audio-"):
            path = "/audio/tts/SpeechSynthesizer"
            inputs.update({"format": "wav", "sample_rate": 24000})
        else:
            path = "/aigc/multimodal-generation/generation"
            inputs["language_type"] = language_type
        output = self._post(path, {"model": self.model, "input": inputs})
        audio_info = output.get("audio")
        if not isinstance(audio_info, dict):
            raise RuntimeError("阿里云 TTS 合成响应缺少 audio")
        if audio_info.get("data"):
            audio = self._decode_audio(audio_info["data"])
        else:
            url = audio_info.get("url")
            try:
                parts = urlsplit(url) if isinstance(url, str) else None
                if parts is None or parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
                    raise ValueError
            except ValueError:
                raise RuntimeError("阿里云 TTS 合成响应缺少有效音频 URL") from None
            try:
                # 音频 URL 可能包含临时签名，不记录 URL，也不附带 API Key。
                with requests.get(url, timeout=60) as response:
                    response.raise_for_status()
                    audio = response.content
            except requests.RequestException:
                raise RuntimeError("阿里云 TTS 音频下载失败，请重新合成或稍后重试") from None
            if not audio:
                raise RuntimeError("阿里云 TTS 返回了空音频")
        audio = self._normalize_wav(audio)
        self._save_audio(audio, output_path)
        return audio

    @staticmethod
    def _clone_audio_source(audio: str | Path) -> str:
        """将本地文件编码为 Data URI，或校验传入的 URL/Data URI。

        本地和 Base64 音频仅校验扩展名/MIME、编码及 10MB 大小限制；
        真实格式、时长、采样率、声道和人声质量由百炼进一步校验。
        公网 URL 交给百炼读取，本地不下载、不改写参考音频。
        """
        max_bytes = 10 * 1024 * 1024
        mime_types = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}
        if not isinstance(audio, (str, Path)):
            raise ValueError("参考音频必须是本地路径、HTTP(S) URL 或 Base64 Data URI")
        if isinstance(audio, str):
            source = AliyunTTS._text(audio, "audio")
            if source.lower().startswith("data:"):
                match = re.fullmatch(
                    r"data:audio/(?:wav|x-wav|mpeg|mp3|mp4|m4a|x-m4a);base64,([A-Za-z0-9+/=]+)",
                    source, re.IGNORECASE,
                )
                if match is None:
                    raise ValueError("参考音频 Data URI 必须是 WAV、MP3 或 M4A 的有效 Base64 数据")
                encoded = match.group(1)
                if len(encoded) > 4 * ((max_bytes + 2) // 3):
                    raise ValueError("参考音频不能超过 10MB")
                try:
                    content = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error):
                    raise ValueError("参考音频的 Base64 编码无效") from None
                if not content or len(content) > max_bytes:
                    raise ValueError("参考音频不能为空或超过 10MB")
                return source
            if "://" in source:
                try:
                    parts = urlsplit(source)
                    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.fragment or any(char.isspace() or ord(char) < 32 for char in source):
                        raise ValueError
                    if parts.port == 0:
                        raise ValueError
                except ValueError:
                    raise ValueError("参考音频 URL 必须为有效 HTTP(S) 地址，不含登录信息或片段") from None
                return source
            audio = Path(source)
        mime = mime_types.get(audio.suffix.lower())
        if mime is None:
            raise ValueError("本地参考音频仅支持 WAV、MP3、M4A")
        try:
            with audio.open("rb") as stream:
                content = stream.read(max_bytes + 1)
        except OSError:
            raise ValueError("无法读取参考音频，请检查文件是否存在以及访问权限") from None
        if not content or len(content) > max_bytes:
            raise ValueError("参考音频不能为空或超过 10MB")
        return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")

    def clone_with_audio(
        self,
        audio: str | Path,
        prefix: str = "soulhaven",
        *,
        language_hints: list[str] | None = None,
    ) -> dict[str, Any]:
        """按参考音频克隆音色，返回含 voice_id 的服务 output。

        audio 支持本地 WAV/MP3/M4A、公网 HTTP(S) URL 或音频 Base64
        Data URI；本地文件只读，上传时使用 input.audio，不用旧版 url。
        参考音频推荐 10–20 秒、最长 60 秒、至少 16kHz，需清晰单人朗读；
        本地及 Data URI 限 10MB，URL 的格式、大小等由百炼检查。
        prefix 为 1–10 位英文字母/数字，language_hints 可省略，或传一个
        语言代码，如 ["zh"]。target_model 固定使用构造时的 self.model。

        本方法只提交创建，不自动轮询、重试或删除云端音色。创建返回 ID
        不代表审核已完成，可用 show() 查状态，status=OK 后再 invoke()。
        自定义音色需继续使用同一目标模型，且该模型本身须支持声音复刻。
        """
        if not isinstance(prefix, str) or not re.fullmatch(r"[A-Za-z0-9]{1,10}", prefix):
            raise ValueError("prefix 必须为 1–10 位英文字母或数字")
        if language_hints is not None:
            if not isinstance(language_hints, list) or len(language_hints) != 1 or not isinstance(language_hints[0], str) or not re.fullmatch(r"[a-z]{2,3}", language_hints[0]):
                raise ValueError("language_hints 必须为只含一个小写语言代码的列表，如 ['zh']")
        inputs = {
            "action": "create_voice", "target_model": self.model,
            "prefix": prefix, "audio": self._clone_audio_source(audio),
        }
        if language_hints is not None:
            inputs["language_hints"] = list(language_hints)
        output = self._post(self.customization_path, {"model": "voice-enrollment", "input": inputs})
        if not isinstance(output.get("voice_id"), str) or not output["voice_id"].strip():
            raise RuntimeError("阿里云 TTS 克隆响应缺少 voice_id，请用 show() 核对云端音色")
        return output
