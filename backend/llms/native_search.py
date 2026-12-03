"""模型自带联网的临时请求适配；搜索协议与结果不写入正式会话历史。"""

import json
from contextlib import closing
from copy import deepcopy
from urllib.parse import urlsplit

from langchain_core.messages import AIMessageChunk, ToolMessage
from langchain_core.messages.ai import add_usage


SEARCH_UNAVAILABLE = (
    "\n本次请求无法使用模型自带联网搜索。只有工具清单包含 web_search 时才可调用它补充查询；"
    "没有可用搜索结果时明确保留不确定性，不得声称已经联网、查证或读过网页。"
)


def search_options(model):
    """按实际服务端协议启用；未知中转及本地模型不猜测参数。"""
    provider = getattr(model, "native_search_provider", "")
    host = urlsplit(str(getattr(model, "openai_api_base", "") or "")).hostname
    if provider == "other":
        provider = {
            "api.deepseek.com": "deepseek", "dashscope.aliyuncs.com": "aliyun",
            "open.bigmodel.cn": "zhipu", "api.moonshot.cn": "kimi",
            "api.moonshot.ai": "kimi", "ark.cn-beijing.volces.com": "volcengine",
            "api.openai.com": "openai",
        }.get(host, "")
    if provider == "aliyun":
        return {"extra_body": {"enable_search": True}, "use_responses_api": False}
    if provider == "deepseek":
        return {"tools": [{"type": "deepseek_web_search"}], "use_responses_api": False}
    if provider == "zhipu":
        return {"tools": [{"type": "web_search", "web_search": {
            "enable": True, "search_engine": "search_pro", "search_result": True,
        }}], "use_responses_api": False}
    if provider == "volcengine":
        return {"web_search_options": {}, "use_responses_api": False}
    if provider == "kimi":
        return {"kimi_formula": True}
    if provider == "openai":
        return {"tools": [{"type": "web_search"}], "use_responses_api": True, "store": False}
    if model.__class__.__module__.startswith("langchain_anthropic"):
        return {"tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]}
    return {}


def unsupported_search(error):
    """只在明确拒绝联网参数/能力时降级；鉴权、余额、网络错误原样失败。"""
    status = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    text = (json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else str(error)).lower()
    if status == 403 and not any(word in text for word in ("not enabled", "not activated", "未开通")):
        return False
    return status in (400, 403, 404, 422) and any(word in text for word in (
        "web_search", "enable_search", "search_pro", "联网", "搜索", "formula", "tools",
    )) and any(word in text for word in (
        "not support", "unsupported", "only support", "unknown", "not allowed", "not available", "not enabled", "not activated",
        "unrecognized", "invalid", "not found", "不支持", "未开通", "不可用", "无效",
    ))


class NativeSearchModel:
    """请求内启用原生搜索，并在首次输出前处理明确的不兼容。"""

    def __init__(self, model, options):
        self.model = model
        self.options = options

    def _bound(self):
        # use_responses_api 是模型属性，不是应发送给服务端的请求参数。
        options = dict(self.options)
        use_responses = options.pop("use_responses_api", None)
        model = self.model
        if use_responses is not None:
            model = model.model_copy(update={"use_responses_api": use_responses})
        return model.bind(**options)

    @staticmethod
    def _fallback_messages(messages):
        result = deepcopy(messages)
        result[0]["content"] += SEARCH_UNAVAILABLE
        return result

    def invoke(self, messages):
        try:
            if self.options.get("kimi_formula"):
                return self._kimi(messages)
            return self._bound().invoke(messages)
        except Exception as error:
            if not unsupported_search(error):
                raise
            return self.model.invoke(self._fallback_messages(messages))

    def stream(self, messages):
        started = False
        try:
            if self.options.get("kimi_formula"):
                # Kimi 的搜索工具轮次先完成，避免把工具请求或临时正文播给玩家。
                result = self._kimi(messages)
                yield AIMessageChunk(content=result.content, additional_kwargs=result.additional_kwargs,
                                     response_metadata=result.response_metadata, usage_metadata=result.usage_metadata)
                return
            with closing(self._bound().stream(messages)) as chunks:
                for chunk in chunks:
                    if chunk.content or chunk.additional_kwargs.get("reasoning_content"):
                        started = True
                    yield chunk
        except Exception as error:
            if started or not unsupported_search(error):
                raise
            with closing(self.model.stream(self._fallback_messages(messages))) as chunks:
                yield from chunks

    def _kimi(self, messages):
        """仅声明并执行官方 web-search Formula，最多执行五个搜索调用。"""
        from backend.tools.search_providers import request_json, SearchServiceError

        base_url = str(self.model.openai_api_base).rstrip("/")
        key = self.model.openai_api_key.get_secret_value()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        path = "/formulas/moonshot/web-search:latest"
        try:
            definitions = request_json(base_url + path + "/tools", headers, method="GET").get("tools")
        except SearchServiceError as error:
            if error.status_code == 404:
                raise SearchServiceError(404, {"message": "web_search formula not found"}) from None
            raise
        if not isinstance(definitions, list) or not definitions or any(
            tool.get("type") != "function" or tool.get("function", {}).get("name") != "web_search"
            for tool in definitions if isinstance(tool, dict)
        ) or any(not isinstance(tool, dict) for tool in definitions):
            raise SearchServiceError(400, {"message": "web_search formula unsupported"})
        history, remaining, usage = deepcopy(messages), 5, None
        for _ in range(6):
            bound = self.model.bind(tools=definitions) if remaining else self.model
            result = bound.invoke(history)
            usage = add_usage(usage, result.usage_metadata)
            calls = result.additional_kwargs.get("tool_calls") or []
            if not calls:
                return result.model_copy(update={"usage_metadata": usage})
            history.append(result)
            for call in calls:
                function = call.get("function") or {}
                if function.get("name") != "web_search" or not call.get("id"):
                    raise ValueError("Kimi 返回了未声明的原生工具调用")
                if not remaining:
                    history.append(ToolMessage(content="本次原生搜索次数已用尽；如资料仍不足且工具清单包含 web_search，可使用灵栖补充搜索。", tool_call_id=call["id"]))
                    continue
                remaining -= 1
                try:
                    fiber = request_json(base_url + path + "/fibers", headers, function)
                    context = fiber.get("context") or {}
                    output = context.get("output") or context.get("encrypted_output")
                    if fiber.get("status") != "succeeded" or not isinstance(output, str) or not output:
                        output = "搜索没有返回可用资料。可根据工具清单使用灵栖 web_search 补充，禁止编造搜索结果。"
                except ValueError:
                    output = "原生搜索暂不可用。可根据工具清单使用灵栖 web_search 补充，禁止编造搜索结果。"
                history.append(ToolMessage(content=output, tool_call_id=call["id"]))
        raise ValueError("Kimi 未能在原生搜索结束后返回角色回复")


def prepare_native_search(model, messages, enabled=True):
    """只为普通角色聊天启用，附件检查、心声、摘要等独立请求不联网。"""
    if not enabled or not messages or "工具使用规则：" not in str(messages[0].get("content", "")):
        return model
    options = search_options(model)
    if not options:
        messages[0]["content"] += SEARCH_UNAVAILABLE
        return model
    return NativeSearchModel(model, options)
