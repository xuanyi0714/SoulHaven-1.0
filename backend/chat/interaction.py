"""线上手机 / 当面双渠道交互：请求渲染、时间注入、格式兜底与前后距离协调。"""

from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Callable

from backend.character.state import default_interaction, normalize_interaction, save_state
from backend.chat.distance import (
    MAX_CONTEXT_TURNS,
    extract_story_text,
    judge_story_item,
    make_cursor,
    read_archive_records,
    verify_cursor,
)
from backend.chat.outputs import (
    BEIJING_TIMEZONE,
    CHANNEL_FACE,
    CHANNEL_PHONE,
    DISTANCE_FAR,
    DISTANCE_NEAR,
    OFFLINE_REPLY_STYLE,
    ONLINE_REPLY_STYLE,
    RESPONSE_FORMAT_PARSER,
    VALID_CHANNELS,
    VALID_DISTANCES,
    coerce_reply_dict,
    now_beijing,
    reply_style_reminder_for,
)
from backend.chat.streaming import stream_events

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_FUNC_CALL_PAREN_RE = re.compile(r"(?<=[A-Za-z0-9_])\([^()\n]*\)")
_PAREN_SEGMENT_RE = re.compile(r"([（(])([^（）()\n]{1,120})([）)])")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_STAGE_BODY_CUES = re.compile(
    r"低头|抬头|垂眸|抬眼|抬眸|转头|扭头|侧过?头|偏过?头|仰头|俯身|起身|站起|坐下|蹲下|走近|转身|后退|"
    r"伸手|抬手|摆手|挥手|招手|握紧|攥紧|捏着|揉着?|揉了揉|搓了搓|抚着?|摸了摸|拍了拍|敲了敲|"
    r"咬唇|抿唇|撇嘴|皱眉|蹙眉|眨眼|闭眼|睁眼|瞪大|移开视线|移开目光|避开视线|避开目光|"
    r"看了一眼|看了看|望向|盯着|凝视|打量|叹气|叹了?口气|轻叹|深吸|咽下|咽了咽|苦笑|轻笑|冷笑|笑了一声|"
    r"勾起嘴角|嘴角|眼眶|眼角|耳根|脸颊|脸色|神色|手指|指尖|手腕|肩膀|脚步|背过身|靠在|趴在|抱住|抱紧|"
    r"拎起|拿起手机|放下手机|收起手机|按灭"
)
_STAGE_TONE_BOUNDARY_CUES = re.compile(
    r"^(?:小声|轻声|低声|冷声|沉声|沉默|停顿|犹豫|迟疑|微微一怔|一怔|愣住|一愣|发愣|"
    r"点头|摇头|嘀咕|喃喃|自言自语|沉默片刻|顿了顿|想了想|思索)"
    r"|(?:地?说|道|问|笑|叹|看|望|盯|走|坐|站|摇头|点头)(?:着|了|了口气|一下|一会|一会儿)?$"
)
_STAGE_THIRD_PERSON_CUES = re.compile(r"(?:^|[，,、\s])(?:她|他|对方)[\u4e00-\u9fff]{0,6}(?:着|了|过)")


class OfflineUnheardError(ValueError):
    """双方处于分开状态时，线下桌面发出的新消息无法送达角色。"""


def parse_channel(value: Any, *, default: str | None = None) -> str:
    if value is None and default is not None:
        return default
    if not isinstance(value, str) or value not in VALID_CHANNELS:
        raise ValueError("channel 必须是 up 或 down")
    return value


def has_obvious_stage_action(content: str) -> bool:
    """轻量检测手机正文中夹带的明显舞台动作括号（保留正常语义括注、颜文字与代码）。"""
    text = str(content or "").strip()
    if not text:
        return False
    cleaned = _CODE_FENCE_RE.sub(" ", text)
    cleaned = _FUNC_CALL_PAREN_RE.sub(" ", cleaned).strip()
    for match in _PAREN_SEGMENT_RE.finditer(cleaned):
        inner = match.group(2).strip()
        if not _CJK_RE.search(inner):
            continue
        if _STAGE_BODY_CUES.search(inner) or _STAGE_THIRD_PERSON_CUES.search(inner):
            return True
        at_boundary = match.start() == 0 or match.end() == len(cleaned)
        if at_boundary and _STAGE_TONE_BOUNDARY_CUES.search(inner):
            return True
    return False


def _prepend_tag_to_content(content: Any, tag: str) -> Any:
    if isinstance(content, list):
        copied = deepcopy(content)
        for block in copied:
            if isinstance(block, dict) and block.get("type") == "text":
                block["text"] = f"{tag}\n{block.get('text', '')}"
                return copied
        copied.insert(0, {"type": "text", "text": tag})
        return copied
    return f"{tag}\n{content}"


def _should_skip_channel_prefix(message: dict[str, Any]) -> bool:
    if message.get("role") == "system":
        return True
    if message.get("_skip_channel_prefix") or message.get("is_summary"):
        return True
    if message.get("message_type") == "world_event":
        return True
    content = message.get("content", "")
    if isinstance(content, str):
        stripped = content.strip()
        if stripped == "本轮需要调用工具" or stripped.startswith((
            "（系统通知", "【临时话题", "话题工具检索到的候选", "【临时分段回复说明",
        )):
            return True
    return False


def render_channel_messages(messages: list[dict[str, Any]], *, force: bool = False) -> list[dict[str, Any]]:
    """只在请求副本上渲染历史渠道标签，不修改原始消息与多模态内容块。"""
    use_channels = force or any("channel" in m for m in messages if isinstance(m, dict))
    rendered: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role not in ("system", "user", "assistant"):
            continue
        content = deepcopy(message.get("content", ""))
        if use_channels and not _should_skip_channel_prefix(message):
            ch = message.get("channel")
            if ch not in VALID_CHANNELS:
                ch = CHANNEL_FACE
            if ch == CHANNEL_PHONE:
                tag = "[手机·玩家]" if role == "user" else "[手机·角色]"
            else:
                tag = "[当面·玩家]" if role == "user" else "[当面·角色]"
            content = _prepend_tag_to_content(content, tag)
        rendered.append({"role": role, "content": content})
    return rendered


def _parse_iso_beijing(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(BEIJING_TIMEZONE)


def _format_elapsed(now_dt: datetime, then_dt: datetime) -> str:
    seconds = (now_dt - then_dt).total_seconds()
    day_diff = (now_dt.date() - then_dt.date()).days
    if seconds < 0:
        return "刚刚"
    if seconds < 60:
        span = "刚刚（不到 1 分钟前）"
    elif seconds < 3600:
        span = f"约 {int(seconds // 60)} 分钟前"
    elif seconds < 86400:
        span = f"约 {int(seconds // 3600)} 小时前"
    else:
        span = f"约 {int(seconds // 86400)} 天前"
    if day_diff == 0:
        return f"今天 · {span}"
    if day_diff == 1:
        return f"昨天 · {span}"
    if day_diff == 2:
        return f"前天 · {span}"
    if day_diff > 2:
        return f"{day_diff} 天前 · {span}"
    return span


def _committed_real_records(session: Any) -> list[dict[str, Any]]:
    try:
        records = read_archive_records(session)
    except (OSError, ValueError):
        records = list(getattr(session, "messages", []) or [])
    result: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        role = rec.get("role")
        if role not in ("user", "assistant"):
            continue
        if rec.get("is_summary") or rec.get("message_type") == "world_event":
            continue
        # 无时间戳、无 reply_id 的首条开场白不冒充有时间节点的互动，仅在无后续记录时略过。
        if idx == 0 and role == "assistant" and not rec.get("sent_at") and not rec.get("reply_id"):
            continue
        result.append(rec)
    return result


def build_phone_time_context(session: Any, *, now_dt: datetime | None = None, dual_channel: bool = False) -> str:
    """汇总当前北京时间、最近真实互动与上一条手机消息时间（排除草稿、摘要与事件通知）。"""
    current = (now_dt or now_beijing()).astimezone(BEIJING_TIMEZONE)
    records = _committed_real_records(session)

    last_any = records[-1] if records else None
    last_phone = next((item for item in reversed(records) if item.get("channel") == CHANNEL_PHONE), None)

    def describe(item: dict[str, Any] | None, empty_label: str) -> str:
        if item is None:
            return empty_label
        ch_label = "手机" if item.get("channel") == CHANNEL_PHONE else "当面"
        spk_label = "玩家" if item.get("role") == "user" else "角色"
        sent_dt = _parse_iso_beijing(item.get("sent_at"))
        if sent_dt is None:
            return f"{ch_label}（{spk_label}），发送时间：未记录（旧记录缺少发送时间，请勿自行编造经过时长）"
        stamp = sent_dt.strftime("%Y-%m-%d %H:%M:%S")
        return f"{ch_label}（{spk_label}），时间：{stamp}（{_format_elapsed(current, sent_dt)}）"

    lines = [
        f"当前真实北京时间（UTC+8）：{current.strftime('%Y-%m-%d %H:%M:%S')}",
        f"最近一次已提交的真实互动：{describe(last_any, '此前暂无带记录的真实互动')}",
        f"上一条已提交的手机消息：{describe(last_phone, '此前暂无手机消息往来记录')}",
        "请严格区分现实发送经过的时间与剧情里约定的时间（如“第二天”“昨晚”），不要把现实间隔误当剧情日期或把缺省时间脑补成几天没见。",
    ]
    if dual_channel:
        lines.append(
            "注意：上方“最近手机往来时间”仅用于你选择 channel=\"up\"（手机发消息）时把握联系间隔；"
            "若你选择 channel=\"down\"（当面回应），请以眼下当面交流为准，不要把手机间隔套用到当面距离上。"
        )
    return "\n".join(lines)


@dataclass
class InteractionTurn:
    input_channel: str
    pre_input_distance: str
    reply_distance: str
    allowed_channels: tuple[str, ...]
    recognition_time: bool
    has_new_user: bool
    pre_cursor: dict[str, Any] | None
    auto_mode: bool = False
    diagnostics: dict[str, Any] = field(default_factory=dict)


def can_auto_judge(session: Any) -> bool:
    owner = getattr(session, "character", session)
    try:
        from backend.chat.get_character import load_settings
        settings = load_settings(session.english_name) or {}
    except Exception:
        settings = {}
    embedding = settings.get("embedding") or {}
    if not isinstance(embedding, dict) or not embedding.get("enabled"):
        return False
    return getattr(owner, "em_llm", None) is not None and getattr(owner, "llm", None) is not None


def _persist_interaction_state(session: Any, distance: str, cursor: dict[str, Any] | None) -> None:
    from backend.llms import llms_main

    next_state = deepcopy(session.state)
    next_state["interaction"] = {
        "distance": distance if distance in VALID_DISTANCES else DISTANCE_NEAR,
        "judged_until": deepcopy(cursor),
    }
    try:
        save_state(llms_main.CHARACTERS_DIR, session.english_name, next_state, session.session_id)
        session.state.clear()
        session.state.update(next_state)
    except OSError as exc:
        print(f"[SoulHaven] 交互状态保存失败：{exc}")


def prepare_interaction_turn(
    session: Any,
    *,
    user_text: str = "",
    input_channel: str = CHANNEL_FACE,
    has_new_user: bool = True,
    cache_dir: Any = None,
    min_similarity: float | None = None,
) -> InteractionTurn:
    """在角色锁内完成生成前距离判定、游标维护与线下拦截校验。"""
    parse_channel(input_channel)
    records = read_archive_records(session)
    saved_interaction = normalize_interaction(session.state.get("interaction"))
    current_distance = saved_interaction["distance"]
    cursor = saved_interaction["judged_until"]
    diagnostics: dict[str, Any] = {"mode": "manual", "prefix_judgements": [], "draft_judgement": None}

    if cursor is not None and not verify_cursor(records, cursor):
        # 游标因归档截断/替换无法核对时，保留当前有效距离并重新定界到当前归档末尾。
        cursor = make_cursor(records, len(records))
        _persist_interaction_state(session, current_distance, cursor)

    auto_mode = can_auto_judge(session)
    if auto_mode:
        diagnostics["mode"] = "auto"
        speaker_role = getattr(session, "name", "") or "角色"
        if cursor is None and len(records) > 1:
            # 旧会话首次启用：以最近的正式可见场景作为一次初始化线索，再接续归档游标。
            visible: list[tuple[str, str]] = []
            for rec in records:
                txt = extract_story_text(rec)
                if txt:
                    spk = "玩家" if rec.get("role") == "user" else speaker_role
                    visible.append((spk, txt))
            if visible:
                ctx = visible[:-1][-MAX_CONTEXT_TURNS:]
                last_spk, last_txt = visible[-1]
                res = judge_story_item(
                    session, current_distance, ctx, last_spk, last_txt,
                    cache_dir=cache_dir, min_similarity=min_similarity,
                )
                diagnostics["prefix_judgements"].append(res)
                if res["decision"] in VALID_DISTANCES:
                    current_distance = res["decision"]
            cursor = make_cursor(records, len(records))
            _persist_interaction_state(session, current_distance, cursor)
        else:
            start_idx = cursor["index"] if cursor is not None else 0
            if start_idx < len(records):
                context_so_far: list[tuple[str, str]] = []
                for rec in records[:start_idx]:
                    txt = extract_story_text(rec)
                    if txt:
                        spk = "玩家" if rec.get("role") == "user" else speaker_role
                        context_so_far.append((spk, txt))
                for pos in range(start_idx + 1, len(records) + 1):
                    rec = records[pos - 1]
                    txt = extract_story_text(rec)
                    if txt:
                        spk = "玩家" if rec.get("role") == "user" else speaker_role
                        res = judge_story_item(
                            session, current_distance, context_so_far, spk, txt,
                            cache_dir=cache_dir, min_similarity=min_similarity,
                        )
                        diagnostics["prefix_judgements"].append(res)
                        if res["decision"] in VALID_DISTANCES:
                            current_distance = res["decision"]
                        context_so_far.append((spk, txt))
                    cursor = make_cursor(records, pos)
                _persist_interaction_state(session, current_distance, cursor)

    pre_input_distance = current_distance
    reply_distance = pre_input_distance

    if has_new_user and auto_mode and str(user_text or "").strip():
        speaker_role = getattr(session, "name", "") or "角色"
        context_before: list[tuple[str, str]] = []
        for rec in records:
            txt = extract_story_text(rec)
            if txt:
                spk = "玩家" if rec.get("role") == "user" else speaker_role
                context_before.append((spk, txt))
        draft_res = judge_story_item(
            session, pre_input_distance, context_before[-MAX_CONTEXT_TURNS:], "玩家", user_text,
            cache_dir=cache_dir, min_similarity=min_similarity,
        )
        diagnostics["draft_judgement"] = draft_res
        if draft_res["decision"] in VALID_DISTANCES:
            reply_distance = draft_res["decision"]

    if has_new_user and input_channel == CHANNEL_FACE and pre_input_distance == DISTANCE_FAR and reply_distance == DISTANCE_FAR:
        raise OfflineUnheardError("你们现在不在一起，当面说的话对方听不到。你可以改用手机发送，或先纠正为“我们其实在一起”。")

    allowed = (CHANNEL_PHONE, CHANNEL_FACE) if reply_distance == DISTANCE_NEAR else (CHANNEL_PHONE,)
    return InteractionTurn(
        input_channel=input_channel,
        pre_input_distance=pre_input_distance,
        reply_distance=reply_distance,
        allowed_channels=allowed,
        recognition_time=True,  # 调用方会覆写为真实开关值。
        has_new_user=has_new_user,
        pre_cursor=cursor,
        auto_mode=auto_mode,
        diagnostics=diagnostics,
    )


def commit_interaction_after_reply(session: Any, turn: InteractionTurn, *, has_new_user: bool = True) -> None:
    """仅在正式归档成功后推进游标；新生成的助手回复留给下一次生成前处理。"""
    records = read_archive_records(session)
    if turn.auto_mode:
        if has_new_user:
            base_idx = turn.pre_cursor["index"] if turn.pre_cursor is not None else 0
            target_idx = base_idx + 1
            if target_idx <= len(records) and records[target_idx - 1].get("role") == "user" and not records[target_idx - 1].get("is_summary"):
                cursor = make_cursor(records, target_idx)
            else:
                cursor = make_cursor(records, len(records))
            _persist_interaction_state(session, turn.reply_distance, cursor)
        else:
            # 继续说或分段后续没有新用户消息，仅保留已提交的前缀游标。
            cursor = turn.pre_cursor if verify_cursor(records, turn.pre_cursor) else make_cursor(records, len(records))
            _persist_interaction_state(session, turn.pre_input_distance, cursor)
    else:
        current = normalize_interaction(session.state.get("interaction"))["distance"]
        end_cursor = make_cursor(records, len(records))
        _persist_interaction_state(session, current, end_cursor)


def set_manual_distance(session: Any, target_distance: str) -> dict[str, Any]:
    """手动纠正当前会话距离，并将游标锚定到当前正式归档末尾。"""
    if target_distance not in VALID_DISTANCES:
        raise ValueError("距离参数必须是 near 或 far")
    with session.operation_lock:
        records = read_archive_records(session)
        end_cursor = make_cursor(records, len(records))
        _persist_interaction_state(session, target_distance, end_cursor)
        return {"session_id": session.session_id, "distance": target_distance}


def apply_turn_prompt(
    working: Any,
    turn: InteractionTurn,
    *,
    locked_channel: str | None = None,
    now_dt: datetime | None = None,
) -> None:
    """在请求副本 system 中写入本轮渠道规则与时间上下文。"""
    base = getattr(working, "_base_system_prompt", None)
    if base is None:
        base = str(working.messages[0].get("content") or "")
        working._base_system_prompt = base

    allowed = (locked_channel,) if locked_channel else turn.allowed_channels
    turn_view = copy(turn)
    turn_view.allowed_channels = allowed
    working._interaction_turn = turn_view

    input_label = "手机" if turn.input_channel == CHANNEL_PHONE else "当面"
    sections: list[str] = [base]

    if set(allowed) == {CHANNEL_PHONE}:
        reason = (
            "本条回复已确定通过手机发送"
            if locked_channel == CHANNEL_PHONE
            else "当前双方不在一起（不具备当面交流条件）"
        )
        sections.append(
            f"【本轮回复渠道约束】\n{reason}。本条回复的 channel 必须填 \"{CHANNEL_PHONE}\"（手机），"
            f"禁止填 \"{CHANNEL_FACE}\"。玩家当前所在桌面：{input_label}。\n" + ONLINE_REPLY_STYLE
        )
        sections.append(build_phone_time_context(working, now_dt=now_dt, dual_channel=False))
    elif set(allowed) == {CHANNEL_FACE}:
        sections.append(
            f"【本轮回复渠道约束】\n本条回复已确定为当面回应，channel 必须填 \"{CHANNEL_FACE}\"（当面），"
            f"禁止填 \"{CHANNEL_PHONE}\"。\n" + OFFLINE_REPLY_STYLE
        )
        if turn.recognition_time:
            current = (now_dt or now_beijing()).astimezone(BEIJING_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
            sections.append(
                f"当前真实北京时间：{current}\n本次请求以该时间作为唯一真实时间，不要被历史记录或用户消息中的时间误导。"
            )
    else:
        sections.append(
            f"【本轮回复渠道规则】\n当前双方具备当面交流条件（near）。你可以自主选择 channel=\"{CHANNEL_FACE}\"（当面）"
            f"或 channel=\"{CHANNEL_PHONE}\"（手机）。当前玩家发送/所在的界面渠道为：{input_label}。\n"
            f"你可以回应同一渠道，也可以自然改用另一渠道（例如当面不好意思说出口的话改用手机发信息，或收到手机信息后当面回应）。\n"
            f"若选择 channel=\"{CHANNEL_FACE}\"：\n{OFFLINE_REPLY_STYLE}\n\n"
            f"若选择 channel=\"{CHANNEL_PHONE}\"：\n{ONLINE_REPLY_STYLE}"
        )
        if turn.recognition_time:
            sections.append(build_phone_time_context(working, now_dt=now_dt, dual_channel=True))

    working.messages[0] = {"role": "system", "content": "\n\n".join(sections)}


def _strip_final_reply_from_stored(content: str) -> str:
    marker = "\n\n# 最终回复\n"
    idx = content.rfind(marker)
    if idx != -1:
        return content[:idx]
    marker2 = "# 最终回复\n"
    if content.startswith(marker2):
        return ""
    return content


def _validate_reply(parsed: Any, content: str, allowed_channels: tuple[str, ...]) -> tuple[str | None, str | None]:
    if not isinstance(parsed, dict):
        return None, "模型未返回角色回复 JSON 对象"
    channel = parsed.get("channel")
    if channel not in VALID_CHANNELS:
        return None, "channel 必须是 \"up\" 或 \"down\""
    if channel not in allowed_channels:
        return channel, f"当前不允许选择 channel=\"{channel}\"，只允许：{'、'.join(allowed_channels)}"
    if not content.strip():
        return channel, "content 不能为空"
    if channel == CHANNEL_PHONE and has_obvious_stage_action(content):
        return channel, "手机回复（channel=\"up\"）的 content 不能包含括号舞台动作或神态描写，如有身体动作请放入 hidden_action 或填“无”"
    return channel, None


def generate_channel_aware_reply(
    working: Any,
    turn: InteractionTurn,
    generate_fn: Callable[[Any], tuple[dict[str, Any], dict[str, Any], Any]],
    *,
    now_dt: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """执行生成，并在渠道/格式无效或双渠道关时间选手机时最多补一次终稿生成。"""
    apply_turn_prompt(working, turn, now_dt=now_dt)
    result, stored, parsed = generate_fn(working)
    content = str(result.get("content") or "").strip()

    from backend.tools.get_current_time import TOOL_FAILURE_FALLBACK
    if content == TOOL_FAILURE_FALLBACK and (not isinstance(parsed, dict) or not parsed.get("channel")):
        fallback_channel = turn.allowed_channels[0] if len(turn.allowed_channels) == 1 else turn.input_channel
        parsed = dict(parsed or {}, channel=fallback_channel, content=content)
        result["channel"] = fallback_channel
        return result, stored, parsed

    raw_channel, err = _validate_reply(parsed, content, turn.allowed_channels)
    dual_available = set(turn.allowed_channels) == {CHANNEL_PHONE, CHANNEL_FACE}
    needs_time_regen = (
        err is None
        and dual_available
        and not turn.recognition_time
        and raw_channel == CHANNEL_PHONE
    )

    if err is None and not needs_time_regen:
        parsed["channel"] = raw_channel
        result["channel"] = raw_channel
        return result, stored, parsed

    if raw_channel in turn.allowed_channels:
        target_channel = raw_channel
    elif len(turn.allowed_channels) == 1:
        target_channel = turn.allowed_channels[0]
    else:
        target_channel = turn.input_channel

    emit = stream_events.get()
    if emit and target_channel == CHANNEL_PHONE:
        emit("typing", {"channel": CHANNEL_PHONE, "session_id": working.session_id})

    retry_working = copy(working)
    retry_working.messages = deepcopy(working.messages)
    had_tool_activity = False
    last_msg = retry_working.messages[-1] if retry_working.messages else None
    if isinstance(last_msg, dict) and last_msg.get("role") == "assistant":
        raw_stored = str(stored.get("content") or "") if isinstance(stored, dict) else ""
        if "# 活动" in raw_stored or "# 结果" in raw_stored:
            had_tool_activity = True
            prefix = _strip_final_reply_from_stored(raw_stored)
            retry_working.messages[-1] = {"role": "assistant", "content": prefix or raw_stored, "_skip_channel_prefix": True}
        else:
            retry_working.messages.pop()

    apply_turn_prompt(retry_working, turn, locked_channel=target_channel, now_dt=now_dt)
    retry_working.messages[0]["content"] += (
        f"\n\n【本轮终稿阶段锁定渠道且禁止调用工具】本轮不再调用任何工具：tool 必须为空字符串 \"\"，tool_args 必须为 {{}}，"
        f"channel 必须填写 \"{target_channel}\"。必须直接以 {{ 开头返回单个 JSON 对象，严禁使用 [ ] 数组包裹。"
    )

    if needs_time_regen and err is None:
        notice = (
            f"（系统通知，非用户发言）你决定通过手机（channel=\"{CHANNEL_PHONE}\"）发送本条回复。"
            "已为你补充当前真实北京时间与最近手机互动时间，请在此基础上直接生成最终的手机消息。"
            f"channel 必须填写 \"{CHANNEL_PHONE}\"，tool 必须为空字符串，tool_args 填 {{}}，"
            "不再调用任何工具，且只输出单个 JSON 对象（禁止 [ ] 数组）。" + reply_style_reminder_for((target_channel,))
        )
    else:
        notice = (
            f"（系统通知，非用户发言）上一次回复未通过格式校验：{err}。"
            f"请保持刚才已取得的事实与工具结果，锁定 channel=\"{target_channel}\"，"
            "重写最终回复的单个 JSON 对象（禁止 [ ] 数组）：tool 必须为空字符串，tool_args 填 {}，不再调用任何工具。"
            + reply_style_reminder_for((target_channel,))
        )

    retry_working.messages.append({"role": "user", "content": notice, "_skip_channel_prefix": True})

    from backend.chat.streaming import invoke_reply
    retry_result = invoke_reply(retry_working, retry_working.messages)
    retry_raw = str(retry_result.get("content") or "")
    try:
        retry_parsed = coerce_reply_dict(RESPONSE_FORMAT_PARSER.parse(retry_raw))
    except Exception as exc:
        raise ValueError("模型修正回复未返回合法 JSON") from exc

    if not isinstance(retry_parsed, dict) or str(retry_parsed.get("tool") or "").strip():
        raise ValueError("模型在最终渠道修正阶段试图调用工具或格式无效")

    retry_content = str(retry_parsed.get("content") or "")
    final_channel, retry_err = _validate_reply(retry_parsed, retry_content, (target_channel,))
    if retry_err is not None or final_channel != target_channel:
        raise ValueError(retry_err or "模型修正回复仍不符合渠道要求")

    retry_result["content"] = retry_content
    retry_result["channel"] = target_channel
    retry_parsed["channel"] = target_channel

    if had_tool_activity:
        prefix = _strip_final_reply_from_stored(str(stored.get("content") or ""))
        new_stored = deepcopy(stored)
        new_stored["content"] = (prefix + "\n\n# 最终回复\n" + retry_content).strip()
        if retry_result.get("reasoning_content"):
            new_stored["reasoning_content"] = retry_result["reasoning_content"]
    else:
        new_stored = {
            "role": "assistant",
            "content": retry_content,
            "reasoning_content": retry_result.get("reasoning_content", ""),
        }
    return retry_result, new_stored, retry_parsed
