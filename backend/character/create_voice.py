"""音色创建流程入口；提供商接入仍由 TTSllm 承接。"""

from pathlib import Path
from backend.TTS.tts_main import TTSllm

VOICE_PREVIEW_TEXT = "你好，我是你创建的专属声音"
# voice-enrollment 的创建预览要求至少 15 字；不把这段内部音频作为玩家试听。
_DESIGN_PREVIEW_TEXT = VOICE_PREVIEW_TEXT + "，很高兴认识你。"


def design_with_text(tts: TTSllm, voice_prompt: str, prefix: str) -> dict:
    """文字创建候选音色；先登记返回 ID，再由统一试听流程合成固定原句。"""
    # 阿里云的内部创建试听至少 15 字；豆包 demo 必须直接用玩家统一原句。
    from backend.tts_llms.volcengine import VolcengineTTS
    preview = VOICE_PREVIEW_TEXT if isinstance(tts.tts_model, VolcengineTTS) or getattr(tts.tts_model, "protocol", None) == "volcengine" else _DESIGN_PREVIEW_TEXT
    result = tts.design_with_text(voice_prompt, preview, prefix)
    return {"voice_id": result["voice_id"], "preview_text": VOICE_PREVIEW_TEXT, "preview_url": result.get("preview_url")}


def clone_with_audio(tts: TTSllm, audio: str | Path, prefix: str, *, language_hints: list[str] | None = None, reference_text: str | None = None) -> dict:
    """参考音频创建候选音色；审核后与文字设计使用相同的试听/保留/删除流程。"""
    options = {"language_hints": language_hints}
    if reference_text is not None:
        options["reference_text"] = reference_text
    result = tts.clone_with_audio(audio, prefix, **options)
    return {"voice_id": result["voice_id"], "preview_text": VOICE_PREVIEW_TEXT, "preview_url": result.get("preview_url")}
