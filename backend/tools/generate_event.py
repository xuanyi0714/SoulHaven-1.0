"""世界事件工具适配：登记异步任务，临时通知后继续角色回复。"""

from backend.tools.get_current_time import GetCurrentTimeTool


EVENT_ACCEPTED_NOTICE = "调用成功，暂时没有结果，无需继续调用，请继续作答。"


class GenerateEventTool(GetCurrentTimeTool):
    name = "generate_event"

    def call(self, character):
        turn = getattr(character, "_event_turn", None)
        notice = "当前会话的事件生成器已关闭，无需继续调用，请继续作答。"
        if turn is not None and turn.enabled:
            try:
                turn.start()
                notice = EVENT_ACCEPTED_NOTICE
            except Exception as exc:
                print(f"[SoulHaven] 世界事件任务未登记：{type(exc).__name__}")
                notice = "本次未能启动事件生成，无需继续调用，请继续作答。"
        notice += (
            "\n（系统临时通知，非用户发言）这是后台事件任务的登记通知，没有事件正文。"
            "不要等待结果，不要编造事件，不向用户提及调用或生成过程。"
            "本次只回复用户原来的话，tool 留空、tool_args 为 {}，按原 JSON 格式输出。"
        )
        # 只让后续模型请求看到临时 user；不执行模型重复提出的工具调用。
        for attempt in range(2):
            result, parsed = self._request_model_and_parse(character, notice)
            content = str(parsed.get("content") or "").strip()
            if not str(parsed.get("tool") or "").strip() and content:
                character.messages[-1] = {"role": "assistant", "content": content}
                result["content"] = content
                return result
            notice += "\n上一次输出无效：禁止再次调用任何工具，必须直接给出最终角色回复。"
        raise ValueError("事件工具后的角色回复无效")
