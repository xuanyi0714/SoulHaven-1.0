"""仅内置现实世界每三条角色消息准备备用话题；工作线程只读本轮快照。"""

from concurrent.futures import Future
from contextlib import contextmanager
import json
import threading

from backend.world.topic_planner import make_topic_request, select_topics, delivery_result, continuation_notice

TOPIC_INTERVAL = 3
TOPIC_TIMEOUT = 45


def assistant_count(messages):
    return sum(m.get("role") == "assistant" and m.get("message_type") != "world_event" for m in messages)


def start_topic_selection(session, latest_user="", *, request=None, has_new_user=True):
    if session.world_id != "reality":
        return None
    count = assistant_count(session.messages)
    if not count or count % TOPIC_INTERVAL:
        return None
    try:
        request = request or make_topic_request(session, latest_user, has_new_user=has_new_user)
        if request is None:
            return None
        future = Future()
        def worker():
            try:
                future.set_result(select_topics(request))
            except Exception as exc:
                print(f"[SoulHaven] 自动话题选择已跳过：{type(exc).__name__}")
                future.set_result({"status": "unavailable", "topics": []})
        threading.Thread(target=worker, daemon=True, name="topic-selection").start()
        return future
    except Exception as exc:
        print(f"[SoulHaven] 话题准备已跳过：{type(exc).__name__}")
        return None


@contextmanager
def topic_context(working, task):
    injected = []
    try:
        outcome = task.result(timeout=TOPIC_TIMEOUT) if task is not None else None
        if isinstance(outcome, dict):
            working._topic_outcome = outcome
        if isinstance(outcome, dict) and outcome.get("topics") and outcome.get("status") == "ok":
            injected = [
                {"role": "assistant", "content": "【临时话题检索结果，仅供参考】\n" + json.dumps(delivery_result(outcome), ensure_ascii=False), "_topic_temporary": True},
                {"role": "user", "content": continuation_notice(outcome), "_topic_temporary": True},
            ]
    except Exception as exc:
        working._topic_outcome = {"status": "unavailable", "topics": []}
        print(f"[SoulHaven] 本轮话题结果不可用：{type(exc).__name__}")
    working.messages.extend(injected)
    try:
        yield
    finally:
        working.messages[:] = [m for m in working.messages if all(m is not item for item in injected)]

