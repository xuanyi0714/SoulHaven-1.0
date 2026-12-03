"""只读查看当前会话最近一条回复的细微动作，不调用模型、不改变观察结果。"""

from backend.chat.outputs import CHANNEL_PHONE
from backend.chat.record_reply import normalize_hidden_action
from backend.memory.sum_up_history import HistoryMemory


def get_hidden_action(character):
    with character.operation_lock:
        records = HistoryMemory.load_display_messages(character)
        if records is None:
            records = character.messages
        latest = next(
            (item for item in reversed(records) if item.get("role") == "assistant" and item.get("message_type") != "world_event"),
            {},
        )
        if latest.get("channel") == CHANNEL_PHONE:
            return {
                "observed": False,
                "content": "本轮没有观察到隐藏的动作。",
                "reply_id": latest.get("reply_id"),
            }
        action = normalize_hidden_action(latest.get("hidden_action"))
        observed = action != "无" and latest.get("hidden_action_observable") is True
        return {
            "observed": observed,
            "content": action if observed else "本轮没有观察到隐藏的动作。",
            "reply_id": latest.get("reply_id"),
        }
