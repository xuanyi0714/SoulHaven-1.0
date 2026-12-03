"""读取当前会话最新回复的即时心里话；没有概率门槛，也不重新调用模型。"""

from backend.chat.outputs import CHANNEL_PHONE
from backend.chat.record_reply import normalize_immediate_thought
from backend.memory.sum_up_history import HistoryMemory


def get_immediate_thought(character):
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
                "available": False,
                "content": "最近一条回复发送在手机上，无法在当面桌面查看即时心里话。",
                "reply_id": latest.get("reply_id"),
            }
        thought = normalize_immediate_thought(latest.get("immediate_thought"))
        return {
            "available": bool(thought),
            "content": thought or "这条回复尚未记录即时心里话。新回复生成后可以查看。",
            "reply_id": latest.get("reply_id"),
        }
