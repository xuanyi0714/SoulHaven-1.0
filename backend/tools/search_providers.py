"""独立搜索服务的 HTTP 协议适配，统一为候选列表与网页正文。"""

import json
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from urllib.parse import urlsplit


SEARCH_PROVIDERS = ("deepseek", "aliyun_iqs", "tavily", "exa", "kimi", "custom")
MAX_RESPONSE = 2 * 1024 * 1024


class SearchServiceError(ValueError):
    def __init__(self, status, body=None):
        super().__init__(f"搜索服务返回 HTTP {status}")
        self.status_code = status
        self.body = body


def request_json(url, headers, payload=None, *, method="POST"):
    """限制响应大小且不跟随重定向，错误消息不包含凭据和服务端原文。"""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("搜索接口地址无效")
    connection_type = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    connection = connection_type(parts.hostname, parts.port, timeout=60)
    try:
        connection.request(method, parts.path or "/", headers=headers,
                           body=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None)
        response = connection.getresponse()
        data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            raise ValueError("搜索接口响应过大")
        try:
            result = json.loads(data)
        except (ValueError, UnicodeError, RecursionError):
            result = None
        if response.status != 200:
            raise SearchServiceError(response.status, result)
        if not isinstance(result, dict):
            raise ValueError("搜索接口返回了无效数据")
        return result
    except (OSError, HTTPException):
        raise ValueError("搜索接口暂时不可用") from None
    finally:
        connection.close()


def provider_request(provider, key, action, payload):
    """独立 Key 只发送给选择的官方服务，绝不借用对话模型 Key。"""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if provider == "deepseek":
        return request_json(f"https://api.deepseek.com/v1/tools/{action}", headers, payload)
    if provider == "kimi":
        if action == "search":
            data = request_json("https://api.moonshot.cn/v1/tools/search", headers, {
                "text_query": payload["query"], "limit": 10, "include_content": False,
            })
            return {"results": data.get("search_results")}
        data = request_json("https://api.moonshot.cn/v1/tools/fetch", headers, payload)
        return {"title": data.get("title"), "content": data.get("markdown")}
    if provider == "tavily":
        if action == "search":
            return request_json("https://api.tavily.com/search", headers, {
                "query": payload["query"], "max_results": 10, "include_answer": False,
                "include_raw_content": False, "search_depth": "basic",
            })
        data = request_json("https://api.tavily.com/extract", headers, {
            "urls": [payload["url"]], "format": "markdown",
        })
        return _page(data, payload["url"], "raw_content")
    if provider == "exa":
        headers = {"x-api-key": key, "Content-Type": "application/json"}
        if action == "search":
            data = request_json("https://api.exa.ai/search", headers, {
                "query": payload["query"], "numResults": 10, "contents": {"highlights": True},
            })
            items = data.get("results")
            if not isinstance(items, list):
                raise ValueError("Exa 未返回有效的搜索结果")
            for item in items:
                if isinstance(item, dict):
                    highlights = item.get("highlights")
                    item["snippet"] = "\n".join(x for x in highlights if isinstance(x, str)) if isinstance(highlights, list) else ""
            return data
        data = request_json("https://api.exa.ai/contents", headers, {
            "urls": [payload["url"]], "text": True,
        })
        return _page(data, payload["url"], "text")
    if provider == "aliyun_iqs":
        if action == "search":
            data = request_json("https://cloud-iqs.aliyuncs.com/search/unified", headers, {
                "query": payload["query"], "engineType": "Generic",
                "contents": {"mainText": False, "markdownText": False, "summary": False},
                "advancedParams": {"numResults": 10},
            })
            items = data.get("pageItems")
            if not isinstance(items, list):
                raise ValueError("IQS 未返回有效的搜索结果")
            return {"results": [{**item, "url": item.get("link")} for item in items if isinstance(item, dict)]}
        data = request_json("https://cloud-iqs.aliyuncs.com/readpage/basic", headers, {
            "url": payload["url"], "maxAge": 0, "formats": ["markdown"],
            "readability": {"readabilityMode": "normal"},
        })
        page = data.get("data")
        if data.get("errorCode") or not isinstance(page, dict) or page.get("statusCode") != 200:
            raise ValueError("IQS 未返回可用的网页正文")
        metadata = page.get("metadata") or {}
        return {"title": metadata.get("title"), "content": page.get("markdown")}
    raise ValueError("未知搜索服务商")


def _page(data, url, field):
    items = data.get("results")
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and item.get("url") == url:
                return {"title": item.get("title"), "content": item.get(field)}
    raise ValueError("抓取接口未返回所选网页的正文")
