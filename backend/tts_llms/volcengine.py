"""豆包语音新版 API Key 接入；不是火山方舟聊天接口或 Coding Plan。

官方尚未核实同一 API Key 下的批量列出/删除接口，明确拒绝对应操作。
设计使用控制台购买的空槽位，克隆也可新建后付费音色；试听使用注册
接口生成的 demo，不能偷偷调用正式合成导致后付费槽位转正。
"""

import base64
import binascii
from io import BytesIO
import json
import re
from urllib.parse import urlsplit
import uuid

import requests

from backend.tts_llms.common import HTTPVoiceProvider, PREVIEW_TEXT, pcm_wav, prefix_name, reference_audio, save_audio, text


class VolcengineTTS(HTTPVoiceProvider):
    display_name = "火山引擎豆包语音"
    base_url = "https://openspeech.bytedance.com/api/v3/tts"
    tuning = {"speech_rate": (-50, 100, 0, 1, "语速"), "loudness_rate": (-50, 100, 0, 1, "音量"), "pitch": (-12, 12, 0, 1, "音高")}
    preview_hosts = ("bytespeech.com", "volces.com")

    def __init__(self, model, api_key, *, speaker_id="", synthesis=None):
        super().__init__(model, api_key, synthesis=synthesis)
        if self.model not in {"seed-tts-2.0", "seed-icl-2.0"}:
            raise ValueError("豆包语音模型请选择 seed-tts-2.0 或 seed-icl-2.0")
        if not isinstance(speaker_id, str) or (speaker_id and not re.fullmatch(r"S_[A-Za-z0-9_-]{1,128}", speaker_id)):
            raise ValueError("预付费空槽位须填写控制台提供的 S_ 开头音色 ID")
        self.speaker_id = speaker_id

    def headers(self):
        return {"X-Api-Key": self.api_key, "X-Api-Resource-Id": self.model, "X-Api-Request-Id": str(uuid.uuid4())}

    @staticmethod
    def speaker_payload(identifier):
        identifier = text(identifier, "音色 ID", 256)
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,255}", identifier):
            raise ValueError("豆包音色 ID 格式无效")
        if identifier.startswith("S_"):
            return {"speaker_id": identifier}
        return {"speaker_id": "custom_speaker_id", "custom_speaker_id": identifier}

    def lookup_voice(self, identifier):
        result = self.json("POST", "/get_voice", json=self.speaker_payload(identifier))
        status = result.get("status")
        if status not in (0, 1, 2, 3, 4):
            raise RuntimeError("豆包语音返回未知音色状态")
        demos = result.get("speaker_status") or []
        demo = next((v.get("demo_audio") for v in demos if isinstance(v, dict) and v.get("model_type") == 4 and v.get("demo_audio")), None)
        return {**result, "voice_id": identifier, "name": identifier, "target_model": "seed-icl-2.0", "status": {0: "NOT_FOUND", 1: "DEPLOYING", 2: "OK", 3: "FAILED", 4: "OK"}[status], "demo_audio": demo or result.get("demo_audio")}

    def _empty_slot(self):
        if self.model != "seed-icl-2.0":
            raise ValueError("创建豆包自定义音色请使用 seed-icl-2.0")
        if self.speaker_id and self.lookup_voice(self.speaker_id)["status"] != "NOT_FOUND":
            raise ValueError("该槽位已有音色或正在训练，为避免覆盖请提供空槽位")

    def design_with_text(self, voice_prompt, preview_text=PREVIEW_TEXT, prefix="soulhaven", *, preview_path=None):
        if preview_path is not None:
            raise ValueError("豆包注册试听请使用声音试听入口下载，不支持 preview_path")
        if not self.speaker_id:
            raise ValueError("豆包文字设计需要先在语音控制台购买空音色槽位，并填写 S_ 开头的 ID")
        self._empty_slot()
        result = self.json("POST", "/voice_design", json={"speaker_id": self.speaker_id, "text": text(preview_text, "试听文字", 300), "prompt": {"text_prompt": text(voice_prompt, "声音描述", 200)}, "language": 0})
        # 不提前下载；先让调用方保存 ID，即使 CDN 下载失败也能恢复候选。
        return {**result, "voice_id": self.speaker_id, "preview_url": result.get("demo_audio")}

    def clone_with_audio(self, audio, prefix="soulhaven", *, reference_text=None, language_hints=None):
        if language_hints is not None:
            raise ValueError("豆包当前接入使用中文统一试听，language_hints 请留空")
        self._empty_slot()
        prefix_name(prefix)
        content, extension = reference_audio(audio)
        identifier = self.speaker_id or "soul" + prefix + uuid.uuid4().hex[:16]
        payload = {**self.speaker_payload(identifier), "audio": {"data": base64.b64encode(content).decode("ascii"), "format": extension}, "language": 0, "extra_params": {"demo_text": PREVIEW_TEXT}}
        if reference_text:
            payload["text"] = text(reference_text, "参考音频原文", 2000)
        result = self.json("POST", "/voice_clone", json=payload)
        demos = result.get("speaker_status") or []
        demo = next((v.get("demo_audio") for v in demos if isinstance(v, dict) and v.get("model_type") == 4 and v.get("demo_audio")), None)
        return {**result, "voice_id": identifier, "preview_url": demo or result.get("demo_audio")}

    def download_preview(self, url):
        """下载云端 demo，不携带 Key、不重定向、不触发正式合成或转正。"""
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
            if parts.scheme != "https" or parts.username is not None or parts.port not in (None, 443) or not any(host == suffix or host.endswith("." + suffix) for suffix in self.preview_hosts):
                raise ValueError
        except (TypeError, ValueError):
            raise RuntimeError("豆包语音未返回可下载的官方试听地址，可稍后重试") from None
        try:
            with requests.get(url, timeout=(10, 60), allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise RuntimeError("豆包试听地址已失效或暂不可用，请重试")
                output = BytesIO()
                for chunk in response.iter_content(65536):
                    output.write(chunk)
                    if output.tell() > 10 * 1024 * 1024:
                        raise RuntimeError("豆包试听文件超出大小限制")
                audio = output.getvalue()
        except requests.RequestException:
            raise RuntimeError("豆包试听下载失败，可重试；未调用正式合成") from None
        return audio

    def invoke(self, text, voice, output_path=None, *, language_type="Chinese", **synthesis):
        from backend.tts_llms.common import text as nonempty
        options = self.options(synthesis)
        pitch = options.pop("pitch", None)
        params = {"text": nonempty(text, "合成文字"), "speaker": nonempty(voice, "voice"), "audio_params": {"format": "pcm", "sample_rate": 24000, **options}}
        if self.model == "seed-icl-2.0":
            params["model"] = "seed-tts-2.0-standard"
        if pitch is not None:
            params["additions"] = json.dumps({"post_process": {"pitch": pitch}})
        audio, finished = BytesIO(), False
        try:
            with self.request("POST", "/unidirectional", json={"req_params": params}, stream=True) as response:
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                        if not isinstance(item, dict) or item.get("code") not in (0, 20000000):
                            raise ValueError
                        if item.get("data"):
                            audio.write(base64.b64decode(item["data"], validate=True))
                        if audio.tell() > 64 * 1024 * 1024:
                            raise ValueError
                        if item["code"] == 20000000:
                            finished = True
                            break
                    except (ValueError, TypeError, binascii.Error):
                        raise RuntimeError("豆包语音合成流失败或返回格式无效") from None
        except requests.RequestException:
            raise RuntimeError("豆包语音合成流中断，请重试") from None
        if not finished:
            raise RuntimeError("豆包语音合成流未正常结束，未保存残缺音频")
        return save_audio(pcm_wav(audio.getvalue()), output_path)
