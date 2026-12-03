"""从已解码的 settings.tts 创建统一 TTS 对象，不读取文件或访问云端。"""

from copy import deepcopy
from typing import Any
import json
from pathlib import Path

from backend.TTS.aliyun import AliyunTTS
from backend.TTS.custom import CustomTTS, validate_base_url
from backend.TTS.tts_main import TTSllm
from backend.tts_llms.catalog import PROVIDERS, normalize_synthesis
from backend.tts_llms.deepseek import DeepSeekTTS
from backend.tts_llms.siliconflow import SiliconFlowTTS
from backend.tts_llms.volcengine import VolcengineTTS
from backend.tts_llms.zhipu import ZhipuTTS


def aliyun_presets(model: str) -> list[dict[str, str]]:
    """读取已核对官方目录的中文可用系统音色，严格按模型匹配。"""
    data = json.loads(Path(__file__).with_name("aliyun_presets.json").read_text(encoding="utf-8"))
    if not isinstance(model, str) or model not in data["models"]:
        raise ValueError("当前模型暂无已核对的官方声线目录，可读取账号已有音色或使用文字设计/声音克隆。")
    return deepcopy(data["models"][model])


def normalize_tts_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    """校验可选 TTS 配置，保留未知字段；未配置或未启用时默认关闭。"""
    if settings is None:
        return {"enabled": False}
    if not isinstance(settings, dict):
        raise ValueError("tts 必须是配置对象")
    result = deepcopy(settings)
    enabled = result.setdefault("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("tts.enabled 必须是布尔值")
    if "auto_read" in result and type(result["auto_read"]) is not bool:
        raise ValueError("tts.auto_read 必须是布尔值")
    for field in ("provider", "model", "api_key", "voice_id", "base_url", "speaker_id", "protocol"):
        value = result.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"tts.{field} 必须是字符串")
        result[field] = value.strip()
    result["provider"] = result["provider"].lower()
    if enabled:
        if result["provider"] not in PROVIDERS:
            raise ValueError("不支持的 TTS 提供商")
        if not result["model"]:
            raise ValueError("tts.model 不能为空")
        if not result["api_key"]:
            raise ValueError("tts.api_key 不能为空")
        if any(not 33 <= ord(char) <= 126 for char in result["api_key"]):
            raise ValueError("TTS 的 api_key 格式无效")
        if result["provider"] == "custom":
            result["base_url"] = validate_base_url(result["base_url"])
            result["protocol"] = result["protocol"] or "aliyun"
            from backend.tts_llms.catalog import connection_info
            connection_info(result)
        if result["provider"] == "zhipu" and result["model"] != "glm-tts":
            raise ValueError("智谱合成模型须为 glm-tts，克隆接口会自动使用 glm-tts-clone")
        if result["provider"] == "deepseek" and result["model"] != "deepseek-tts":
            raise ValueError("DeepSeek TTS 服务标识须为 deepseek-tts")
        if result["provider"] == "volcengine":
            # 构造不联网，统一检查资源标识及可选槽位格式。
            VolcengineTTS(result["model"], result["api_key"], speaker_id=result["speaker_id"])
        result["synthesis"] = normalize_synthesis(result["provider"], result.get("synthesis"), result["protocol"])
    return result


def build_tts(settings: dict[str, Any] | None) -> TTSllm | None:
    """启用时构造官方或自定义兼容 TTS，关闭时返回 None；构造不发请求。"""
    config = normalize_tts_settings(settings)
    if not config["enabled"]:
        return None
    if config["provider"] == "custom":
        return TTSllm(CustomTTS(model=config["model"], api_key=config["api_key"], base_url=config["base_url"], protocol=config["protocol"], synthesis=config["synthesis"], speaker_id=config["speaker_id"]))
    providers = {"siliconflow": SiliconFlowTTS, "zhipu": ZhipuTTS, "deepseek": DeepSeekTTS, "volcengine": VolcengineTTS}
    if config["provider"] in providers:
        options = {"synthesis": config["synthesis"]}
        if config["provider"] == "volcengine":
            options["speaker_id"] = config["speaker_id"]
        return TTSllm(providers[config["provider"]](model=config["model"], api_key=config["api_key"], **options))
    return TTSllm(AliyunTTS(model=config["model"], api_key=config["api_key"]))
