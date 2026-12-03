"""角色对话的记忆、时间与深度思考处理。

普通聊天、继续说与流式事件在这里调度；分段回复由 segmented_reply.py 实现。
模型与工具在会话副本内生成，record_reply.py 统一格式化、归档并提交成功回复。
临时时间、续答通知与失败请求不会写入正式 messages。
附件内容块与识别检查交给 file_reading.attachments，仅将文本清单交给归档。

兼容参数名 character/working 在对话链路中表示 ChatSession；共用配置由所属角色提供。
"""

from typing import Any

from backend.chat.interaction import (
    commit_interaction_after_reply,
    generate_channel_aware_reply,
    parse_channel,
    prepare_interaction_turn,
)
from backend.chat.outputs import CHANNEL_FACE, now_beijing, reply_style_reminder_for
from backend.chat.streaming import stream_events
from backend.chat.reply_support import USER_MESSAGE_TEMPLATE, generate_temporary_reply
from backend.chat.session import ChatSession
from backend.world.event_generator import event_generation_turn
from backend.world.topic_generator import start_topic_selection, topic_context
from backend.world.topic_planner import make_topic_request
from backend.memory.sum_up_history import HistoryMemory
from backend.chat.record_reply import record_reply
from backend.file_reading.attachments import prepare_attachment_turn, generate_attachment_reply
from backend.file_reading.storage import UploadStorage, validate_upload_ids

# 自动压缩阈值：约 200 轮对话后再总结（每轮 user + assistant 两条），
# 减少频繁压缩导致的缓存失效和 token 消耗。
AUTO_SUMMARY_THRESHOLD = 400  # 自动总结消息数阈值（200 轮 × 2 条）


def chat(
    character: ChatSession,
    user_message: str,
    recognition_time: bool = True,
    deep_thinking: bool = True,
    segmented_reply: bool | None = None,
    attachment_ids: list[str] | None = None,
    world_event_enabled: bool = False,
    channel: str = CHANNEL_FACE,
) -> dict[str, Any]:
    """副本中生成，成功后通过 record_reply 统一提交消息、原始文件和向量。"""
    from copy import copy, deepcopy
    if not isinstance(user_message, str):
        raise ValueError("用户消息不能为空")
    input_channel = parse_channel(channel)
    if attachment_ids is not None:
        validate_upload_ids(attachment_ids)
    if not isinstance(recognition_time, bool) or not isinstance(deep_thinking, bool):
        raise ValueError("recognition_time 和 deep_thinking 必须是布尔值")
    if segmented_reply is None:
        segmented_reply = character.segmented_reply
    if not isinstance(segmented_reply, bool):
        raise ValueError("segmented_reply 必须是布尔值")
    if not isinstance(world_event_enabled, bool):
        raise ValueError("world_event_enabled 必须是布尔值")
    with character.operation_lock, event_generation_turn(character, world_event_enabled):
        if not character.messages or character.messages[0].get("role") != "system":
            raise ValueError("角色 messages 缺少位于下标 0 的系统提示词")
        character._deep_thinking = deep_thinking
        if len(character.messages) >= AUTO_SUMMARY_THRESHOLD:
            HistoryMemory.sum_up_history(character.messages, character)
        if not user_message.strip():
            pending_files = UploadStorage().read_pending(character.english_name, character.session_id, attachment_ids)
            if not pending_files:
                raise ValueError("用户消息与待发送附件不能同时为空")
        turn = prepare_interaction_turn(
            character,
            user_text=user_message,
            input_channel=input_channel,
            has_new_user=True,
        )
        turn.recognition_time = recognition_time
        emit = stream_events.get()
        if emit:
            emit("route", {
                "session_id": character.session_id,
                "input_channel": input_channel,
                "allowed_channels": list(turn.allowed_channels),
                "distance": turn.reply_distance,
            })
        attachments = prepare_attachment_turn(character, user_message, attachment_ids)
        if not user_message.strip() and attachments is None:
            raise ValueError("用户消息与待发送附件不能同时为空")
        topic_request = make_topic_request(character, attachments.history_text() if attachments else user_message)
        topic_task = start_topic_selection(character, request=topic_request)
        if segmented_reply:
            from backend.chat.segmented_reply import chat_segmented
            return chat_segmented(
                character, user_message, recognition_time, deep_thinking,
                attachments, topic_task, topic_request, turn=turn,
            )
        working = copy(character)
        working.messages = deepcopy(character.messages)
        working.state = deepcopy(character.state)
        working._topic_request = topic_request
        now_dt = now_beijing()
        user_stamp = now_dt.isoformat(timespec="seconds")
        stored_user = attachments.history_text() if attachments else user_message
        if recognition_time:
            stored_user = USER_MESSAGE_TEMPLATE.format(
                beijing_time=now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                user_message=stored_user,
            )
        working.messages.append({
            "role": "user",
            "content": attachments.content() if attachments else user_message,
            "channel": input_channel,
        })
        with topic_context(working, topic_task):
            result, stored, parsed = generate_attachment_reply(
                working,
                attachments,
                lambda w: generate_channel_aware_reply(w, turn, generate_temporary_reply, now_dt=now_dt),
            )
        reply_channel = result.get("channel") or parsed.get("channel") or input_channel
        record_reply(
            character,
            result,
            parsed,
            stored=stored,
            user_message=stored_user,
            user_channel=input_channel,
            assistant_channel=reply_channel,
            user_sent_at=user_stamp,
            assistant_sent_at=now_beijing().isoformat(timespec="seconds"),
        )
        commit_interaction_after_reply(character, turn, has_new_user=True)
        result["distance"] = character.state["interaction"]["distance"]
        result["session_id"] = character.session_id
        if attachments:
            attachments.finish(result)
        return result


def continue_say(
    character: ChatSession,
    recognition_time: bool = True,
    deep_thinking: bool = True,
    world_event_enabled: bool = False,
    channel: str = CHANNEL_FACE,
) -> dict[str, Any]:
    """用临时消息续说，只归档助手回复，不保存临时用户提示。

    已有消息末尾连续超过三条 assistant 时，提醒角色温和询问用户。
    工具执行也使用副本；文件归档成功后才提交真实内存中的回复。
    """
    from copy import copy, deepcopy
    input_channel = parse_channel(channel)
    if not isinstance(recognition_time, bool) or not isinstance(deep_thinking, bool):
        raise ValueError("recognition_time 和 deep_thinking 必须是布尔值")
    if not isinstance(world_event_enabled, bool):
        raise ValueError("world_event_enabled 必须是布尔值")
    with character.operation_lock, event_generation_turn(character, world_event_enabled):
        if not character.messages or character.messages[0].get("role") != "system":
            raise ValueError("角色缺少系统提示词")
        consecutive = 0
        for message in reversed(character.messages):
            if message.get("message_type") == "world_event":
                continue
            if message.get("role") != "assistant":
                break
            consecutive += 1
        if len(character.messages) >= AUTO_SUMMARY_THRESHOLD:
            HistoryMemory.sum_up_history(character.messages, character)
        turn = prepare_interaction_turn(
            character,
            user_text="",
            input_channel=input_channel,
            has_new_user=False,
        )
        turn.recognition_time = recognition_time
        emit = stream_events.get()
        if emit:
            emit("route", {
                "session_id": character.session_id,
                "input_channel": input_channel,
                "allowed_channels": list(turn.allowed_channels),
                "distance": turn.reply_distance,
            })
        topic_request = make_topic_request(character, has_new_user=False)
        topic_task = start_topic_selection(character, request=topic_request, has_new_user=False)
        character._deep_thinking = deep_thinking
        working = copy(character)
        working.messages = deepcopy(character.messages)
        working.state = deepcopy(character.state)
        working._topic_request = topic_request
        notice = (
            "本轮用户没有输入新的消息，只希望你继续接话。请承接刚才的话题，"
            "自然补充一小段，避免重复已经说过的内容；不要替用户编造发言、行动或回应，"
            "也不要提到本提示、按钮或系统操作。保持角色原本的身份和语气。"
            + reply_style_reminder_for(turn.allowed_channels)
        )
        if consecutive > 3:
            notice += (
                f"你已经连续发送了{consecutive}条消息，用户一直没有反应。"
                "请注意给对方留出回应空间，用符合人设的温和方式轻轻点一下对方，"
                "例如确认对方还在不在、是否想换个话题；不要指责、催促或擅自猜测对方的想法。"
            )
        working.messages.append({"role": "user", "content": notice, "_skip_channel_prefix": True})
        now_dt = now_beijing()
        with topic_context(working, topic_task):
            result, stored, parsed = generate_channel_aware_reply(
                working, turn, generate_temporary_reply, now_dt=now_dt,
            )
        reply_channel = result.get("channel") or parsed.get("channel") or CHANNEL_FACE
        record_reply(
            character,
            result,
            parsed,
            stored=stored,
            allow_affection=False,
            assistant_channel=reply_channel,
            assistant_sent_at=now_beijing().isoformat(timespec="seconds"),
        )
        commit_interaction_after_reply(character, turn, has_new_user=False)
        result["distance"] = character.state["interaction"]["distance"]
        result["session_id"] = character.session_id
        return result


def chat_stream(
    character,
    message,
    recognition_time,
    deep_thinking,
    emit,
    segmented_reply=None,
    attachment_ids=None,
    world_event_enabled=False,
    channel=CHANNEL_FACE,
):
    """绑定聊天事件；普通/继续说传输分片，分段还传输逐段完成事件。"""
    with character.operation_lock:
        emit("check", "")
        token = stream_events.set(emit)
        try:
            if message is None:
                return continue_say(
                    character, recognition_time, deep_thinking, world_event_enabled, channel=channel,
                )
            return chat(
                character, message, recognition_time, deep_thinking,
                segmented_reply, attachment_ids, world_event_enabled, channel=channel,
            )
        finally:
            stream_events.reset(token)
