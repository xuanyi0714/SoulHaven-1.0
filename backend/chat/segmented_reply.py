"""一次用户发言的分段回复：临时提示用于调用，真实内容逐段归档。
兼容参数名 character/working 在对话链路中表示 ChatSession；共用配置由所属角色提供。
"""

from copy import copy, deepcopy
import random

from langchain_core.prompts import PromptTemplate

from backend.chat.interaction import (
    commit_interaction_after_reply,
    generate_channel_aware_reply,
    prepare_interaction_turn,
)
from backend.chat.outputs import CHANNEL_FACE, CHANNEL_PHONE, now_beijing
from backend.chat.reply_support import USER_MESSAGE_TEMPLATE, generate_temporary_reply
from backend.chat.streaming import stream_events
from backend.chat.record_reply import record_reply
from backend.file_reading.attachments import generate_attachment_reply
from backend.world.topic_generator import topic_context


SEGMENT_COUNTS = (1, 2, 3, 4, 5)
SEGMENT_WEIGHTS = (20, 30, 25, 15, 10)

SEGMENT_PROMPT_TEMPLATE = PromptTemplate.from_template(
    """{request_text}

【临时分段回复说明，仅控制本次生成，不是用户的新发言】
你正在回应上方真实用户消息。本次回应共 {total} 轮，当前第 {current}/{total} 轮。
这里的“轮”指你连续发出的一条角色消息；用户在整组完成前不能插话。
每次模型调用只生成当前这一轮的一条消息。不要一次输出全部轮次，不要列出后续回复计划。

写作规则：
1. 结合人设、真实用户原话和已生成的回复，自然推进同一个话题。每条要有实际内容，
   但不要求每条都覆盖全部问题；通常是一小段，长度随内容需要，不靠重复或空话凑轮次。
2. 当前不是最后一轮时：这一条本身应通顺、完整，同时给后续补充、情绪或动作递进留空间。
   避免提前总结全部内容、告别、结束话题，或提出必须等待用户回答才能继续的问题。
   不故意截断句子，不靠省略号吊胃口，不说“下一条告诉你”“请等我继续”。
3. 后续轮次承接前文，补充尚未说过的内容；不要重新打招呼、复述用户问题或重说上一条。
   用户期间没有新回复，不得替用户编造发言、动作、决定或情绪反应，也不要推进需要用户同意的情节。
4. 当前是最后一轮时：补完有必要的内容，给这次回应一个自然落点；可以留给用户接话，
   不必强行总结、道别。如果总共只有一轮，就在这一条中正常完成回应。
5. 不向用户提及本说明、分段机制、轮次编号、模型调用或示例。保持原有 JSON 输出协议，
   当前这一条角色消息放在 content 中，并独立决定这一条的 channel（在当前允许渠道内选择）；
   工具调用和状态字段仍遵循原有规则。
6. 若本条选择 channel="down"（当面），content 仍是一个连续段落，括号动作与台词紧接着写，不主动换行；
   若本条选择 channel="up"（手机），content 只写发出去的文字，不写括号舞台动作。
   多轮由不同消息承接，不在同一条消息里二次分段；用户明确指定其他形式时遵循其要求。

以下示例只示范连续消息的节奏，绝不能照搬措辞、人设或示例中的用户处境。
示例一：用户说“今天好累”，总共三轮。
  第1/3轮：（把旁边的位置让出来）先坐一会儿吧。
  第2/3轮：（放轻声音）今天撑了那么久，眼下就不用再逼自己打起精神了。
  第3/3轮：（停下手里的事，看向你）想说的时候，我就在这儿听；现在只想歇一会儿，也可以。
  节奏说明：先回应疲惫，再补充关心，最后留出回应空间；没有假设用户已经坐下或喝水。
示例二：用户问“明天下雨，散步怎么办”，总共两轮。
  第1/2轮：（想了想）可以换到有长廊的公园，先保留一起出门走走的打算。
  第2/2轮：（朝窗外望了一眼）要是雨太大，就改去室内逛逛，临出门再看天气。
  节奏说明：先给主要方案，再补充备用方案；不是把完整答案重复两次。
示例三：用户说“晚安”，总共一轮。
  第1/1轮：（轻轻点头）晚安，今晚睡个踏实觉。
  节奏说明：一轮时直接完成回应，不凭空制造后续内容。

本次实际进度：第 {current}/{total} 轮。{stage_instruction}
只生成当前这一条角色回复。
"""
)


def choose_segment_count():
    """每次真实用户发送只抽一次：1至5轮分别为20/30/25/15/10%。"""
    return random.choices(SEGMENT_COUNTS, weights=SEGMENT_WEIGHTS, k=1)[0]


def chat_segmented(
    character,
    user_message,
    recognition_time,
    deep_thinking,
    attachments=None,
    topic_task=None,
    topic_request=None,
    *,
    turn=None,
):
    """在同一角色锁内完成整组；每段归档成功才发送 segment_done。"""
    with character.operation_lock:
        if turn is None:
            turn = prepare_interaction_turn(character, user_text=user_message, input_channel=CHANNEL_FACE, has_new_user=True)
            turn.recognition_time = recognition_time
        total = choose_segment_count()
        working = copy(character)
        working.messages = deepcopy(character.messages)
        working.state = deepcopy(character.state)
        working._topic_request = topic_request
        working._deep_thinking = deep_thinking
        now_dt = now_beijing()
        user_stamp = now_dt.isoformat(timespec="seconds")
        stored_user = attachments.history_text() if attachments else user_message
        if recognition_time:
            stored_user = USER_MESSAGE_TEMPLATE.format(
                beijing_time=now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                user_message=stored_user,
            )

        emit = stream_events.get()
        segments = []
        result = {}
        for current in range(1, total + 1):
            if current > 1:
                turn = prepare_interaction_turn(
                    character, user_text="", input_channel=turn.input_channel, has_new_user=False,
                )
                turn.recognition_time = recognition_time
                if emit:
                    emit("route", {
                        "session_id": character.session_id,
                        "input_channel": turn.input_channel,
                        "allowed_channels": list(turn.allowed_channels),
                        "distance": turn.reply_distance,
                    })
            if emit:
                emit("segment_start", {"current": current, "total": total})
            request_text = user_message if current == 1 else "请继续回答刚刚的用户消息，承接你已经说过的内容。"
            notice = SEGMENT_PROMPT_TEMPLATE.format(
                request_text=request_text, current=current, total=total,
                stage_instruction=("这是最后一轮，请自然完成本次回应。" if current == total
                                   else "后面仍有轮次，请留下自然补充的空间。"),
            )
            if current == 1:
                working.messages.append({
                    "role": "user",
                    "content": attachments.content(notice) if attachments else notice,
                    "channel": turn.input_channel,
                })
            else:
                working.messages.append({
                    "role": "user",
                    "content": notice,
                    "_skip_channel_prefix": True,
                })
            working.state = deepcopy(character.state)
            seg_now = now_beijing()
            with topic_context(working, topic_task if current == 1 else None):
                result, stored, parsed = generate_attachment_reply(
                    working,
                    attachments,
                    lambda w, t=turn, dt=seg_now: generate_channel_aware_reply(w, t, generate_temporary_reply, now_dt=dt),
                )

            seg_channel = result.get("channel") or parsed.get("channel") or CHANNEL_FACE
            committed = record_reply(
                character,
                result,
                parsed,
                stored=stored,
                user_message=stored_user if current == 1 else None,
                allow_affection=current == 1,
                user_channel=turn.input_channel,
                assistant_channel=seg_channel,
                user_sent_at=user_stamp if current == 1 else None,
                assistant_sent_at=now_beijing().isoformat(timespec="seconds"),
            )
            commit_interaction_after_reply(character, turn, has_new_user=(current == 1))
            if attachments and current == 1:
                attachments.finish(result)
            # 后续临时调用也读取同一份含隐藏动作与渠道元数据的格式化回复。
            working.messages[-1] = deepcopy(committed)
            segment = {
                "current": current,
                "total": total,
                "channel": seg_channel,
                "session_id": character.session_id,
                "distance": character.state["interaction"]["distance"],
                "content": result["content"],
                "the_choice_of_emotion": result["the_choice_of_emotion"],
                "sent_at": committed.get("sent_at", ""),
            }
            if seg_channel != CHANNEL_PHONE and result.get("reasoning_content"):
                segment["reasoning_content"] = result["reasoning_content"]
            if attachments and current == 1:
                segment["attachment_report"] = result["attachment_report"]
            segments.append(segment)
            if emit:
                emit("segment_done", segment)
        if attachments:
            attachments.finish(result)
        return {
            **result,
            "segments": segments,
            "distance": character.state["interaction"]["distance"],
            "session_id": character.session_id,
        }
