"""硅基流动官方 Speech API：合成、上传克隆、查询和删除自定义音色。"""

import base64

from backend.tts_llms.common import HTTPVoiceProvider, prefix_name, reference_audio, save_audio, text, wav_audio


class SiliconFlowTTS(HTTPVoiceProvider):
    display_name = "硅基流动 TTS"
    base_url = "https://api.siliconflow.cn/v1"
    tuning = {"speed": (.25, 4, 1, .05, "语速"), "gain": (-10, 10, 0, .5, "增益（dB）")}

    def show(self):
        result = self.json("GET", "/audio/voice/list")
        items = result.get("results")
        if not isinstance(items, list) or any(not isinstance(item, dict) or not item.get("uri") or not item.get("model") for item in items):
            raise RuntimeError("硅基流动 TTS 音色列表格式无效")
        return [{**item, "voice_id": item["uri"], "name": item.get("customName") or item["uri"], "target_model": item["model"], "status": "OK"} for item in items]

    def delete(self, voice_id):
        voice_id = text(voice_id, "voice_id")
        if not voice_id.startswith("speech:"):
            raise ValueError("只能删除硅基流动自定义音色 URI")
        # 官方成功响应是字符串，不能要求每个成功响应都是 JSON 对象。
        with self.request("POST", "/audio/voice/deletions", json={"uri": voice_id}) as response:
            try:
                result = response.json()
            except ValueError:
                result = None
            if isinstance(result, dict) and (result.get("error") or result.get("code") not in (None, 0, 200)):
                raise RuntimeError("硅基流动 TTS 删除失败，请核对账号音色")
        return True

    def clone_with_audio(self, audio, prefix="soulhaven", *, reference_text=None, language_hints=None):
        if language_hints is not None:
            raise ValueError("硅基流动克隆通过参考音频原文确定发音，不接收 language_hints")
        # 平台必填参考音频原文，不能用统一试听句冒充原文。
        transcript = text(reference_text, "参考音频原文", 2000)
        content, extension = reference_audio(audio, allowed=("wav", "mp3"))
        mime = "audio/wav" if extension == "wav" else "audio/mpeg"
        result = self.json("POST", "/uploads/audio/voice", json={"model": self.model, "customName": prefix_name(prefix), "text": transcript, "audio": f"data:{mime};base64," + base64.b64encode(content).decode("ascii")})
        return {**result, "voice_id": text(result.get("uri"), "云端音色 URI")}

    def invoke(self, text, voice, output_path=None, *, language_type="Chinese", **synthesis):
        from backend.tts_llms.common import text as nonempty
        payload = {"model": self.model, "input": nonempty(text, "合成文字"), "voice": nonempty(voice, "voice"), "response_format": "wav", "sample_rate": 24000, **self.options(synthesis)}
        with self.request("POST", "/audio/speech", json=payload) as response:
            audio = wav_audio(response.content)
        return save_audio(audio, output_path)
