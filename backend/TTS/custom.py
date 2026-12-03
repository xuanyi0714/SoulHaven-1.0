"""按用户选择的现有 TTS 协议调用自定义服务地址；默认兼容旧阿里云配置。"""

from urllib.parse import urlsplit

from backend.TTS.aliyun import AliyunTTS


def validate_base_url(value: str) -> str:
    """校验服务公共前缀，不接受账号、查询串、片段或控制字符。"""
    try:
        if not isinstance(value, str) or not value.strip() or len(value) > 2048:
            raise ValueError
        value = value.strip().rstrip("/")
        if any(not 33 <= ord(char) <= 126 or char in "\\?#" for char in value):
            raise ValueError
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.port == 0:
            raise ValueError
    except ValueError:
        raise ValueError("自定义 TTS Base URL 须为不含账号、查询参数或片段的有效 HTTP(S) 服务前缀") from None
    return value


class CustomTTS:
    """使用已实现的路径、鉴权和收发结构；构造及设置地址均不联网。"""

    def __init__(self, model, api_key, base_url, *, protocol="aliyun", synthesis=None, speaker_id=""):
        from backend.tts_llms.catalog import connection_info, normalize_synthesis
        from backend.tts_llms.siliconflow import SiliconFlowTTS
        from backend.tts_llms.zhipu import ZhipuTTS
        from backend.tts_llms.volcengine import VolcengineTTS
        from backend.tts_llms.deepseek import DeepSeekTTS
        self.base_url = validate_base_url(base_url)
        info = connection_info({"provider": "custom", "protocol": protocol})
        self.protocol = info["protocol"]
        options = normalize_synthesis("custom", synthesis, self.protocol)
        classes = {"aliyun": AliyunTTS, "siliconflow": SiliconFlowTTS, "zhipu": ZhipuTTS, "volcengine": VolcengineTTS, "deepseek": DeepSeekTTS}
        kwargs = {} if self.protocol == "aliyun" else {"synthesis": options}
        if self.protocol == "volcengine":
            kwargs["speaker_id"] = speaker_id
        self.adapter = classes[self.protocol](model, api_key, **kwargs)
        self.adapter.base_url = self.base_url
        self.adapter.display_name = info["name"]
        self.adapter.preview_hosts = (urlsplit(self.base_url).hostname, "bytespeech.com", "volces.com")
        self.model, self.api_key = self.adapter.model, self.adapter.api_key

    def _call(self, method, *args, **kwargs):
        try:
            return getattr(self.adapter, method)(*args, **kwargs)
        except RuntimeError as error:
            raise RuntimeError(str(error).replace("阿里云 TTS", "自定义阿里云兼容 TTS")) from None

    def show(self):
        return self._call("show")

    def delete(self, voice_id):
        return self._call("delete", voice_id)

    def delete_all(self):
        return self._call("delete_all")

    def design_with_text(self, *args, **kwargs):
        return self._call("design_with_text", *args, **kwargs)

    def clone_with_audio(self, *args, **kwargs):
        return self._call("clone_with_audio", *args, **kwargs)

    def invoke(self, *args, **kwargs):
        return self._call("invoke", *args, **kwargs)

    def __getattr__(self, name):
        # 豆包指定 ID 查询及注册 demo 下载属于适配器可选能力。
        return getattr(self.adapter, name)
