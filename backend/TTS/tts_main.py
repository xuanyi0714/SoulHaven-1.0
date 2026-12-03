"""统一 TTS 调用接口；仅委托提供商对象，不保存配置或触发额外请求。"""

from pathlib import Path
from typing import Any


class TTSllm:
    """接收已构造的 TTS 模型对象，统一六个公开方法。

    提供商须实现与 AliyunTTS 相同的参数和返回值约定。可选参数原样
    转发，省略时沿用提供商默认值；结果和异常不包装、不吞掉。
    各家未开放的能力由适配器明确报错；页面依据能力目录展示选项。
    """

    def __init__(self, tts_model: Any) -> None:
        methods = ("show", "delete", "delete_all", "design_with_text", "invoke", "clone_with_audio")
        if any(not callable(getattr(tts_model, method, None)) for method in methods):
            raise TypeError("tts_model 必须实现 show、delete、delete_all、design_with_text、invoke 和 clone_with_audio 方法")
        self.tts_model = tts_model

    def show(self) -> list[dict[str, Any]]:
        """返回提供商可访问的自定义音色列表。"""
        return self.tts_model.show()

    def delete(self, voice_id: str) -> bool:
        """删除指定音色。"""
        return self.tts_model.delete(voice_id)

    def delete_all(self) -> dict[str, list]:
        """按提供商约定删除全部自定义音色。"""
        return self.tts_model.delete_all()

    def design_with_text(self, voice_prompt: str, *args, **kwargs) -> dict[str, Any]:
        """转发文字设计及 preview_text、prefix、preview_path 等可选参数。"""
        return self.tts_model.design_with_text(voice_prompt, *args, **kwargs)

    def invoke(self, text: str, voice: str, *args, **kwargs) -> bytes:
        """转发指定音色合成及 output_path、language_type 等可选参数。"""
        return self.tts_model.invoke(text, voice, *args, **kwargs)

    def clone_with_audio(self, audio: str | Path, *args, **kwargs) -> dict[str, Any]:
        """转发参考音频克隆及 prefix、language_hints 等可选参数。"""
        return self.tts_model.clone_with_audio(audio, *args, **kwargs)
