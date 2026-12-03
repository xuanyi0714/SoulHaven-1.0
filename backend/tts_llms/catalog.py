"""2026-11-15 核对的能力和内置音色子集；不把目录等同于账号权限。"""

from copy import deepcopy

from backend.tts_llms.common import tuning_options
from backend.tts_llms.siliconflow import SiliconFlowTTS
from backend.tts_llms.volcengine import VolcengineTTS
from backend.tts_llms.zhipu import ZhipuTTS

PROVIDERS = {
    "aliyun": {"name": "阿里云", "model": "qwen-audio-3.1-tts-flash", "methods": ["design", "clone", "existing"], "account_voices": True, "cloud_delete": True, "extensions": ["wav", "mp3", "m4a"], "prompt_limit": 500, "tuning": {}},
    "siliconflow": {"name": "硅基流动", "model": "FunAudioLLM/CosyVoice2-0.5B", "methods": ["clone", "existing"], "account_voices": True, "cloud_delete": True, "extensions": ["wav", "mp3"], "reference_text_required": True, "tuning": SiliconFlowTTS.tuning, "note": "克隆需要参考音频的准确原文，且账号须完成实名认证。"},
    "zhipu": {"name": "智谱", "model": "glm-tts", "methods": ["clone", "existing"], "account_voices": True, "cloud_delete": True, "extensions": ["wav", "mp3"], "tuning": ZhipuTTS.tuning},
    "volcengine": {"name": "火山引擎 · 豆包语音", "model": "seed-tts-2.0", "methods": ["design", "clone", "existing"], "account_voices": False, "lookup": True, "cloud_delete": False, "extensions": ["wav", "mp3", "m4a"], "prompt_limit": 200, "tuning": VolcengineTTS.tuning, "note": "使用豆包语音控制台的新版 API Key。内置声线使用 seed-tts-2.0；设计/克隆使用 seed-icl-2.0。文字设计须提供已购买的空槽位 ID；留空克隆槽位将创建后付费音色，首次正式合成会收取槽位费。试听只下载注册 demo，保留不会转正；本机移出不删除云端音色，未转正后付费音色 7 天后由服务方清理。"},
    "deepseek": {"name": "DeepSeek", "model": "deepseek-tts", "methods": ["existing"], "account_voices": False, "cloud_delete": False, "extensions": [], "tuning": {}, "note": "当前开放 Stella / Tide 内置声线，不支持克隆、文字设计或调速。deepseek-tts 仅为灵栖中的服务标识，官方接口不接收 model 参数。"},
    "custom": {"name": "自定义", "model": "", "methods": ["design", "clone"], "account_voices": False, "cloud_delete": True, "extensions": ["wav", "mp3", "m4a"], "prompt_limit": 500, "tuning": {}},
}

PROTOCOLS = {key: {**deepcopy(value), "base_url_example": address} for key, value, address in [
    ("aliyun", PROVIDERS["aliyun"], "https://example.com/api/v1/services"),
    ("siliconflow", PROVIDERS["siliconflow"], "https://example.com/v1"),
    ("zhipu", PROVIDERS["zhipu"], "https://example.com/api/paas/v4"),
    ("volcengine", PROVIDERS["volcengine"], "https://example.com/api/v3/tts"),
    ("deepseek", PROVIDERS["deepseek"], "https://example.com/v1"),
]}


def provider_info(provider):
    if provider not in PROVIDERS:
        raise ValueError("不支持的 TTS 提供商")
    return deepcopy(PROVIDERS[provider])


def connection_info(config):
    """按实际协议决定能力；老 custom 配置未写协议时兼容到 aliyun。"""
    provider = config.get("provider")
    if provider != "custom":
        return {**provider_info(provider), "protocol": provider}
    protocol = config.get("protocol") or "aliyun"
    if protocol not in PROTOCOLS:
        raise ValueError("请选择有效的自定义 TTS 协议")
    return {**deepcopy(PROTOCOLS[protocol]), "protocol": protocol, "name": "自定义 · " + PROTOCOLS[protocol]["name"] + "兼容"}


def normalize_synthesis(provider, values, protocol=""):
    return tuning_options(values, connection_info({"provider": provider, "protocol": protocol})["tuning"])


def presets(provider, model, protocol=""):
    """返回经过核对的内置声线子集；未知模型不猜测兼容性。"""
    if provider == "custom":
        provider = connection_info({"provider": provider, "protocol": protocol})["protocol"]
    if provider == "aliyun":
        from backend.TTS.factory import aliyun_presets
        return aliyun_presets(model)
    if provider == "siliconflow" and model == "FunAudioLLM/CosyVoice2-0.5B":
        items = [(model + ":" + identifier, name, category) for identifier, name, category in [("alex", "沉稳男声 Alex", "male"), ("benjamin", "低沉男声 Benjamin", "male"), ("charles", "磁性男声 Charles", "male"), ("david", "欢快男声 David", "male"), ("anna", "沉稳女声 Anna", "female"), ("bella", "热情女声 Bella", "female"), ("claire", "温柔女声 Claire", "female"), ("diana", "欢快女声 Diana", "female")]]
    elif provider == "zhipu" and model == "glm-tts":
        items = [(identifier, name, "unknown") for identifier, name in [("tongtong", "彤彤"), ("chuichui", "锤锤"), ("xiaochen", "小陈"), ("jam", "jam"), ("kazi", "kazi"), ("douji", "douji"), ("luodo", "luodo")]]
    elif provider == "volcengine" and model == "seed-tts-2.0":
        items = [("zh_female_vv_uranus_bigtts", "Vivi 2.0", "female"), ("zh_female_xiaohe_uranus_bigtts", "小何 2.0", "female"), ("zh_male_m191_uranus_bigtts", "云舟 2.0", "male"), ("zh_male_taocheng_uranus_bigtts", "小天 2.0", "male")]
    elif provider == "deepseek" and model == "deepseek-tts":
        items = [("stella", "Stella", "female"), ("tide", "Tide", "male")]
    else:
        return []
    return [{"voice_id": identifier, "name": name, "category": category, "source": "builtin", "model": model} for identifier, name, category in items]
