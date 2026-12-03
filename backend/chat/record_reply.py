"""成功回复统一归档；上下文包含隐藏动作和即时心里话，界面只取正文。"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import random
import uuid

from langchain_core.prompts import PromptTemplate

from backend.chat.outputs import CHANNEL_FACE, CHANNEL_PHONE, VALID_CHANNELS, now_beijing
from backend.chat.reply_support import finish_response
from backend.memory.sum_up_history import HistoryMemory


HIDDEN_ACTION_MARKER = "\n\n【隐藏动作 · 不代表用户已察觉】\n"
IMMEDIATE_THOUGHT_MARKER = "\n\n【即时心里话 · 当时的私下念头，不代表用户已知】\n"
ASSISTANT_MESSAGE_TEMPLATE = PromptTemplate.from_template(
    "{reply}" + HIDDEN_ACTION_MARKER + "{hidden_action}"
    + IMMEDIATE_THOUGHT_MARKER + "{immediate_thought}"
)


def normalize_hidden_action(value):
    if not isinstance(value, str):
        return "无"
    text = value.strip()
    return "无" if text.lower() in ("", "无", "无。", "没有", "none", "null") else text


def visible_reply(message):
    """兼容旧消息及仅剩 Markdown 的归档，隐藏部分不经历史接口泄漏。"""
    if isinstance(message.get("display_content"), str):
        return message["display_content"]
    content = str(message.get("content") or "")
    if message.get("role") == "assistant":
        content = content.rsplit(IMMEDIATE_THOUGHT_MARKER, 1)[0]
        content = content.rsplit(HIDDEN_ACTION_MARKER, 1)[0]
    return content


def normalize_immediate_thought(value):
    """缺字段或旧模型不支持时保留缺失，不替角色编造即时念头。"""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return "" if text.lower() in ("", "无", "无。", "没有", "none", "null") else text


def format_reply(result, parsed, stored=None, *, assistant_channel=None, sent_at=None):
    """保留工具记录，格式化正文、隐藏动作与即时心里话供后续模型读取。"""
    content = str(result.get("content") or "")
    if not content.strip():
        raise ValueError("模型没有返回内容")
    message = deepcopy(stored) if stored else {"role": "assistant", "content": content}
    if message.get("role") != "assistant":
        raise ValueError("只能记录 assistant 回复")
    message.pop("_skip_channel_prefix", None)
    channel = assistant_channel or (parsed or {}).get("channel") or result.get("channel") or CHANNEL_FACE
    if channel not in VALID_CHANNELS:
        channel = CHANNEL_FACE
    action = normalize_hidden_action((parsed or {}).get("hidden_action"))
    thought = normalize_immediate_thought((parsed or {}).get("immediate_thought"))
    stamp = sent_at or now_beijing().isoformat(timespec="seconds")
    # 线上手机消息严禁观察或播报隐藏动作。
    observable = False if channel == CHANNEL_PHONE else (action != "无" and random.random() < 0.5)
    message.update(
        content=ASSISTANT_MESSAGE_TEMPLATE.format(
            reply=message["content"], hidden_action=action, immediate_thought=thought or "未记录",
        ),
        display_content=content,
        hidden_action=action,
        immediate_thought=thought,
        hidden_action_observable=observable,
        reply_id=uuid.uuid4().hex,
        reasoning_content=result.get("reasoning_content", ""),
        channel=channel,
        sent_at=stamp,
    )
    result["channel"] = channel
    result["sent_at"] = stamp
    return message


def record_reply(
    character,
    result,
    parsed,
    *,
    stored=None,
    user_message=None,
    allow_affection=True,
    user_channel=CHANNEL_FACE,
    assistant_channel=None,
    user_sent_at=None,
    assistant_sent_at=None,
):
    """先归档再提交 messages/state；续说只存 assistant，向量失败不影响文本。"""
    with character.operation_lock:
        u_channel = user_channel if user_channel in VALID_CHANNELS else CHANNEL_FACE
        stamp = now_beijing().isoformat(timespec="seconds")
        message = format_reply(
            result,
            parsed,
            stored,
            assistant_channel=assistant_channel,
            sent_at=assistant_sent_at or stamp,
        )
        committed = (
            [{
                "role": "user",
                "content": user_message,
                "channel": u_channel,
                "sent_at": user_sent_at or stamp,
            }, message]
            if user_message is not None else [message]
        )
        HistoryMemory._append_original_messages(character, committed)
        character.messages.extend(deepcopy(committed))
        finish_response(character, result, parsed, allow_affection=allow_affection)
        if character.em_llm is not None:
            from backend.memory.add_in_chromadb import ChromadbAppend
            try:
                ChromadbAppend.append(character, HistoryMemory._format_messages(committed))
            except Exception as exc:
                print(f"[SoulHaven] 回复向量写入失败，原始历史已保留：{exc}")
        return message
