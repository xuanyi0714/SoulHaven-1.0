"""智谱 GLM-TTS 与 GLM-TTS-Clone，使用普通开放平台 API Key。"""

from backend.tts_llms.common import HTTPVoiceProvider, PREVIEW_TEXT, prefix_name, reference_audio, save_audio, text, wav_audio
from urllib.parse import quote


class ZhipuTTS(HTTPVoiceProvider):
    display_name = "智谱 TTS"
    base_url = "https://open.bigmodel.cn/api/paas/v4"
    tuning = {"speed": (.5, 2, 1, .05, "语速"), "volume": (.1, 10, 1, .1, "音量")}

    def show(self):
        result = self.json("GET", "/voice/list", params={"voiceType": "PRIVATE"})
        items = result.get("voice_list")
        if not isinstance(items, list) or any(not isinstance(item, dict) or not item.get("voice") for item in items):
            raise RuntimeError("智谱 TTS 音色列表格式无效")
        return [{**item, "voice_id": item["voice"], "name": item.get("voice_name") or item["voice"], "target_model": "glm-tts", "status": "OK"} for item in items if item.get("voice_type") == "PRIVATE"]

    def delete(self, voice_id):
        voice_id = text(voice_id, "voice_id")
        self.json("POST", "/voice/delete", json={"voice": voice_id})
        return True

    def clone_with_audio(self, audio, prefix="soulhaven", *, reference_text=None, language_hints=None):
        if language_hints is not None:
            raise ValueError("智谱克隆接口不接收 language_hints")
        prefix_name(prefix)
        if reference_text is not None and (not isinstance(reference_text, str) or len(reference_text) > 2000):
            raise ValueError("参考音频原文最多 2000 字")
        content, extension = reference_audio(audio, allowed=("wav", "mp3"))
        uploaded = self.json("POST", "/files", data={"purpose": "voice-clone-input"}, files={"file": ("reference." + extension, content, "audio/wav" if extension == "wav" else "audio/mpeg")})
        file_id = text(uploaded.get("id"), "参考音频文件 ID")
        payload = {"model": "glm-tts-clone", "voice_name": prefix, "input": PREVIEW_TEXT, "file_id": file_id}
        if reference_text:
            payload["text"] = reference_text.strip()
        try:
            result = self.json("POST", "/voice/clone", json=payload)
        finally:
            # 仅清理本次上传的临时参考文件，失败不遮蔽克隆结果，不动其他文件。
            try:
                self.json("DELETE", "/files/" + quote(file_id, safe=""))
            except RuntimeError:
                pass
        return {**result, "voice_id": text(result.get("voice"), "云端音色 ID")}

    def invoke(self, text, voice, output_path=None, *, language_type="Chinese", **synthesis):
        from backend.tts_llms.common import text as nonempty
        payload = {"model": self.model, "input": nonempty(text, "合成文字", 1024), "voice": nonempty(voice, "voice"), "response_format": "wav", "stream": False, **self.options(synthesis)}
        with self.request("POST", "/audio/speech", json=payload) as response:
            audio = wav_audio(response.content)
        return save_audio(audio, output_path)
