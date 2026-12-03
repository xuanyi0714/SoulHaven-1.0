"""Read the existing Markdown transcript for display when the structured archive is unavailable.

This module never writes files or restores the model's summarized context.
"""
from pathlib import Path
import hashlib
import json
import re

_ROLE = re.compile(r"^# (user|assistant|system)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def read_markdown_messages(path: Path) -> list[dict[str, str]] | None:
    """Parse writer-produced # user / # assistant blocks, respecting fenced code."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    messages = []
    role = None
    lines = []
    fence = None

    def flush():
        content = "\n".join(lines).strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})

    for line in text.splitlines():
        marker = _FENCE.match(line)
        if fence:
            lines.append(line)
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        heading = _ROLE.fullmatch(line)
        if heading:
            flush()
            role, lines = heading[1], []
        else:
            if role:
                lines.append(line)
                if marker:
                    fence = marker[1]
    flush()
    return messages or None


def complete_display_history(structured, markdown):
    """Use a longer Markdown archive only when all JSON records still align in order.

    This also handles a JSON file recreated after it was lost, keeping older MD
    rounds visible after the next successful chat. Structured metadata is retained.
    """
    if not markdown:
        return structured
    if not structured:
        return markdown
    if len(markdown) <= len(structured):
        return structured
    matched = 0
    merged = []
    for message in markdown:
        if matched < len(structured) and (
            message.get("role") == structured[matched].get("role")
            and message.get("content", "").strip() == structured[matched].get("content", "").strip()
        ):
            merged.append(structured[matched])
            matched += 1
        else:
            merged.append(message)
    return merged if matched == len(structured) else structured


def message_reference(session, message, position=0):
    """新回复复用归档 reply_id；旧记录只读计算编号，不改历史文件。"""
    from backend.chat.record_reply import visible_reply
    identity = message.get("reply_id")
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{32}", identity):
        identity = [position, message.get("role"), visible_reply(message)]
    payload = [session.english_name, session.session_id, (session.info or {}).get("created_at"), identity]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def display_messages(session, channel=None):
    """复用既有完整 JSON/Markdown 展示规则；先按完整时间线编号，再按需按渠道过滤。"""
    from backend.chat.outputs import CHANNEL_FACE, CHANNEL_PHONE, VALID_CHANNELS
    from backend.chat.record_reply import visible_reply
    from backend.llms import llms_main
    from backend.memory.sum_up_history import HistoryMemory
    if channel is not None and channel not in VALID_CHANNELS:
        raise ValueError("channel 必须是 up 或 down")
    records = HistoryMemory.load_display_messages(session)
    markdown, original, _ = HistoryMemory._get_paths(session.english_name, session.session_id)
    root = llms_main.CHARACTERS_DIR.resolve()
    directory = (root / session.english_name).resolve()
    safe = directory.parent == root and markdown.resolve().is_relative_to(directory) and original.resolve().is_relative_to(directory)
    if safe:
        records = complete_display_history(records, read_markdown_messages(markdown))
    if records is None:
        if safe and markdown.is_file() and original.is_file() and markdown.stat().st_size == original.stat().st_size == 0:
            records = []
        else:
            records = list(session.messages)
    result = []
    for position, message in enumerate(records):
        role = message.get("role")
        if role not in ("user", "assistant") or message.get("is_summary"):
            continue
        content = visible_reply(message)
        if role == "user":
            content = re.sub(r"^\*\*\*该信息发送时间：[^\n]*\*\*\*\n?", "", content, count=1)
        if not content:
            continue
        event = role == "assistant" and (message.get("message_type") == "world_event" or str(message.get("content") or "").startswith("【世界事件】"))
        if event and content.startswith("【世界事件】"):
            content = content[len("【世界事件】"):]
        msg_channel = CHANNEL_FACE if event else message.get("channel")
        if msg_channel not in VALID_CHANNELS:
            msg_channel = CHANNEL_FACE
        sent_at = message.get("sent_at") if isinstance(message.get("sent_at"), str) else ""
        item = {"role": role, "content": content, "channel": msg_channel, "sent_at": sent_at}
        if event:
            item["message_type"] = "world_event"
        if role == "assistant":
            item["message_id"] = message_reference(session, message, position)
            if msg_channel != CHANNEL_PHONE and isinstance(message.get("reasoning_content"), str) and message["reasoning_content"].strip():
                item["reasoning_content"] = message["reasoning_content"]
        if channel is None or msg_channel == channel:
            result.append(item)
    return result


def latest_reply_reference(session):
    """成功归档后的请求线程调用；不读整段历史，不获取或构造模型。"""
    for position in range(len(session.messages) - 1, -1, -1):
        message = session.messages[position]
        if message.get("role") == "assistant" and message.get("message_type") != "world_event" and message.get("reply_id"):
            return message_reference(session, message, position)
    return None
