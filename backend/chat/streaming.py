"""在当前聊天轮次中转发思考和可展示的正文。
兼容参数名 character/working 在对话链路中表示 ChatSession；共用配置由所属角色提供。
"""

import json
import re
from collections.abc import Callable
from contextvars import ContextVar


stream_events: ContextVar[Callable[[str, str | dict[str, object]], None] | None] = ContextVar(
    "stream_events", default=None
)

# 先确认模型决定直接回复及合法渠道，再读取顶层 content。其他 JSON 字段始终留在后端。
_REPLY_START = re.compile(
    r'\s*(?:\x60{3}(?:json)?\s*)?\{\s*"tool"\s*:\s*""\s*,\s*"channel"\s*:\s*"(up|down)"\s*,\s*"content"\s*:\s*"'
)
_CHANNEL_FIRST_START = re.compile(
    r'\s*(?:\x60{3}(?:json)?\s*)?\{\s*"tool"\s*:\s*""\s*,\s*"channel"\s*:\s*"([^"]*)"'
)
_TOOL_FIRST = re.compile(r'\s*(?:\x60{3}(?:json)?\s*)?\{\s*"tool"\s*:\s*("(?:[^"\\]|\\.)*")')
_STRING_PART = re.compile(
    r'(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]'
    r'|u(?![dD][89a-fA-F])[0-9a-fA-F]{4}'
    r'|u[dD][89aAbB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}))+'
)


class ReplyFragments:
    """只发送已接收完整的字符，支持跨分片的字段名、引号和 Unicode 转义。"""

    def __init__(self, allowed_channels: tuple[str, ...] = ("up", "down")):
        self.allowed_channels = tuple(allowed_channels)
        self.buffer = ""
        self.reading = False
        self.finished = False
        self.decision = None
        self.channel = None

    def feed(self, text: str) -> str:
        if self.finished:
            return ""
        self.buffer += text
        if not self.reading:
            decision = _TOOL_FIRST.match(self.buffer)
            if decision:
                tool_value = json.loads(decision[1]).strip()
                if tool_value:
                    self.decision = "tool"
                    self.finished = True
                    self.buffer = ""
                    return ""
            channel_match = _CHANNEL_FIRST_START.match(self.buffer)
            if channel_match:
                ch = channel_match[1]
                if ch not in self.allowed_channels:
                    self.decision = "invalid_channel"
                    self.finished = True
                    self.buffer = ""
                    return ""
                if ch == "up":
                    self.decision = "up"
                    self.channel = "up"
                    self.finished = True
                    self.buffer = ""
                    return ""
            start = _REPLY_START.match(self.buffer)
            if start is None:
                return ""
            ch = start[1]
            if ch not in self.allowed_channels or ch != "down":
                return ""
            self.decision = "down"
            self.channel = "down"
            self.buffer = self.buffer[start.end():]
            self.reading = True

        match = _STRING_PART.match(self.buffer)
        decoded = ""
        if match:
            decoded = json.loads('"' + match[0] + '"')
            self.buffer = self.buffer[match.end():]
        if self.buffer.startswith('"'):
            self.finished = True
            self.buffer = ""
        return decoded


def invoke_reply(character, messages):
    """让普通聊天和工具后的回复复用各自原有的完整结果处理。"""
    emit = stream_events.get()
    if emit is None or not getattr(character, "stream_output", False):
        if emit is not None:
            emit("check", "")
        return character.invoke(messages)

    turn = getattr(character, "_interaction_turn", None)
    allowed_channels = getattr(turn, "allowed_channels", ("up", "down"))
    session_id = getattr(character, "session_id", "default")
    fragments = ReplyFragments(allowed_channels=allowed_channels)
    pending_reasoning = []
    tool_announced = False
    down_announced = False
    up_announced = False
    emit("start", "")

    def publish(kind: str, text: str) -> None:
        nonlocal tool_announced, down_announced, up_announced
        if kind == "reasoning":
            if fragments.decision == "down":
                emit(kind, text)
            elif fragments.decision is None:
                pending_reasoning.append(text)
        if kind == "content":
            text = fragments.feed(text)
            if fragments.decision == "tool":
                pending_reasoning.clear()
                if not tool_announced:
                    emit("tool_call", "tool")
                    tool_announced = True
            elif fragments.decision == "up":
                pending_reasoning.clear()
                if not up_announced:
                    emit("typing", {"channel": "up", "session_id": session_id})
                    up_announced = True
            elif fragments.decision == "invalid_channel":
                pending_reasoning.clear()
            elif fragments.decision == "down":
                if not down_announced:
                    emit("channel", {"channel": "down", "session_id": session_id})
                    down_announced = True
                for chunk in pending_reasoning:
                    emit("reasoning", chunk)
                pending_reasoning.clear()
                if text:
                    emit("content", text)
        # 即使没有可见正文，也给传输层机会检查连接是否已经关闭。
        emit("check", "")

    result = character.invoke_stream(messages, publish)
    if fragments.decision is None:
        # 模型没有遵循 tool/channel/content 首字段约定：完整解析后才路由，决策前不泄露片段。
        from backend.chat.outputs import RESPONSE_FORMAT_PARSER, coerce_reply_dict
        try:
            parsed = coerce_reply_dict(RESPONSE_FORMAT_PARSER.parse(result.get("content", "")))
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            if str(parsed.get("tool") or "").strip():
                emit("tool_call", "tool")
            else:
                ch = parsed.get("channel")
                if ch == "up" and "up" in allowed_channels:
                    emit("typing", {"channel": "up", "session_id": session_id})
                elif ch == "down" and "down" in allowed_channels:
                    emit("channel", {"channel": "down", "session_id": session_id})
                    for chunk in pending_reasoning:
                        emit("reasoning", chunk)
    emit("check", "")
    return result
