"""会话世界事件开关与已归档事件的只读增量接口；不触发生成。"""
from flask import jsonify, request

from backend.api.history import display_messages
from backend.api.sessions import resolve_session
from backend.world.event_generator import get_event_settings, set_event_enabled


def register_world_event_routes(api, characters, json_error):
    @api.route("/characters/<english_name>/world-events/settings", methods=["GET", "PUT"])
    def settings(english_name):
        session = resolve_session(characters, english_name)
        try:
            if request.method == "PUT":
                data = request.get_json(silent=True)
                if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
                    return json_error("事件开关必须是布尔值", 400)
                enabled = set_event_enabled(session, data["enabled"])
            else:
                with session.operation_lock:
                    enabled = get_event_settings(session)["enabled"]
            response = jsonify({"enabled": enabled})
            response.headers["Cache-Control"] = "no-store"
            return response
        except (ValueError, OSError):
            return json_error("事件设置读取或保存失败", 400)

    @api.get("/characters/<english_name>/world-events")
    def events(english_name):
        session = resolve_session(characters, english_name)
        try:
            after = int(request.args.get("after", "0"))
            if after < 0:
                raise ValueError
        except ValueError:
            return json_error("事件游标无效", 400)
        with session.operation_lock:
            records = [m for m in display_messages(session) if m.get("message_type") == "world_event"]
        if after > len(records):
            after = len(records)
        response = jsonify({"events": records[after:], "cursor": len(records)})
        response.headers["Cache-Control"] = "no-store"
        return response
