"""隐藏动作、即时心里话与角色共用的查看提醒偏好。"""

from flask import jsonify, request

from backend.api.sessions import resolve_session
from backend.chat.get_character import load_settings, save_settings
from backend.chat.interaction import parse_channel
from backend.chat.outputs import CHANNEL_FACE, CHANNEL_PHONE
from backend.character.hidden_action import get_hidden_action
from backend.character.immediate_thought import get_immediate_thought

WARNING_KINDS = ("reasoning", "hidden_action", "immediate_thought")


def register_reveal_routes(api, characters, json_error):
    @api.route("/characters/<english_name>/reveal-settings", methods=["GET", "PUT"])
    def reveal_settings(english_name):
        character = characters.get(english_name)
        if character is None:
            return json_error("角色不存在", 404)
        data = request.get_json(silent=True)
        if request.method == "PUT":
            if (not isinstance(data, dict) or not data
                    or set(data) - set(WARNING_KINDS)
                    or any(type(value) is not bool for value in data.values())):
                return json_error("仅接受 reasoning、hidden_action、immediate_thought 布尔提醒设置", 400)
        try:
            with character.operation_lock:
                if request.method == "PUT":
                    save_settings(english_name, {"reveal_warnings": data})
                settings = load_settings(english_name) or {}
                warnings = settings.get("reveal_warnings") or {}
                response = jsonify({key: warnings.get(key) is not False for key in WARNING_KINDS})
        except (OSError, ValueError, TypeError):
            return json_error("查看提醒设置读写失败，请重试", 500)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.post("/characters/<english_name>/immediate-thought")
    def immediate_thought(english_name):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("acknowledged") is not True:
            return json_error("请先确认查看即时心里话的提醒", 400)
        if "channel" in data:
            try:
                ch = parse_channel(data["channel"])
            except ValueError as exc:
                return json_error(str(exc), 400)
            if ch == CHANNEL_PHONE:
                return json_error("手机桌面不支持查看即时心里话", 400)
        session = resolve_session(characters, english_name)
        try:
            response = jsonify(get_immediate_thought(session))
        except (OSError, ValueError, TypeError):
            return json_error("即时心里话暂时无法读取，请重试", 500)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.post("/characters/<english_name>/hidden-action")
    def hidden_action(english_name):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("acknowledged") is not True:
            return json_error("请先确认查看隐藏动作的提醒", 400)
        if "channel" in data:
            try:
                ch = parse_channel(data["channel"])
            except ValueError as exc:
                return json_error(str(exc), 400)
            if ch == CHANNEL_PHONE:
                return json_error("手机桌面不支持观察隐藏动作", 400)
        session = resolve_session(characters, english_name)
        try:
            response = jsonify(get_hidden_action(session))
        except (OSError, ValueError, TypeError):
            return json_error("隐藏动作暂时无法读取，请重试", 500)
        response.headers["Cache-Control"] = "no-store"
        return response
