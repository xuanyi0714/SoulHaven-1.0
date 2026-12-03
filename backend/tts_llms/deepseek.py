"""DeepSeek 官方 /v1/tools/tts；model 是本地服务标识，不发送虚构模型参数。"""

import json

from backend.tts_llms.common import HTTPVoiceProvider, save_audio, wav_audio


class DeepSeekTTS(HTTPVoiceProvider):
    display_name = "DeepSeek TTS"
    base_url = "https://api.deepseek.com/v1"

    def show(self):
        """官方当前仅开放两种内置声线，没有可列出的自定义音色。"""
        return []

    def delete_all(self):
        self.unsupported("自定义音色管理")

    def invoke(self, text, voice, output_path=None, *, language_type="Chinese", **synthesis):
        from backend.tts_llms.common import text as nonempty
        text = nonempty(text, "合成文字")
        if voice not in {"stella", "tide"}:
            raise ValueError("DeepSeek 当前仅支持 stella 或 tide 声线")
        if sum(2 if '\u4e00' <= char <= '\u9fff' else 1 for char in text) > 10000:
            raise ValueError("DeepSeek 单次合成超过 10000 计费字符")
        self.options(synthesis)
        payload = {"text": text, "voice_id": voice, "format": "wav", "filter_markdown": True}
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > 65536:
            raise ValueError("DeepSeek 合成请求不能超过 64KiB")
        with self.request("POST", "/tools/tts", json=payload) as response:
            audio = wav_audio(response.content)
        return save_audio(audio, output_path)
