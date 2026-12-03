"""会话语音播放及角色共用自动朗读偏好；不接受客户端提供的合成正文。"""

from io import BytesIO
import re

from flask import jsonify, request, send_file

from backend.api.history import display_messages, message_reference
from backend.api.sessions import resolve_session
from backend.chat.get_character import load_settings, save_settings
from backend.chat.record_reply import visible_reply
from backend.character.speech import available, generate_speech


def auto_read_enabled(session):
    settings = load_settings(session.english_name) or {}
    return available(session) and (settings.get("tts") or {}).get("auto_read", True) is True


def find_reply(session, message_id):
    # 新消息直接读取已提交快照，分段合成不等待下一段模型请求；旧历史只读回退。
    for position, message in reversed(list(enumerate(list(session.messages)))):
        if message.get("role") == "assistant" and message.get("message_type") != "world_event" and message.get("reply_id") and message_reference(session, message, position) == message_id:
            return visible_reply(message)
    for message in display_messages(session):
        if message.get("role") == "assistant" and message.get("message_type") != "world_event" and message.get("message_id") == message_id:
            return message["content"]
    raise LookupError("消息不存在或历史已变化，请刷新会话")


def register_speech_routes(api, characters, json_error):
    @api.route("/characters/<english_name>/speech-settings", methods=["GET", "PUT"])
    def speech_settings(english_name):
        session = resolve_session(characters, english_name, allow_loaded=True)
        if request.method == "PUT":
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or set(data) - {"auto_read", "session_id"} or type(data.get("auto_read")) is not bool:
                return json_error("auto_read 必须是布尔值", 400)
            if not available(session):
                return json_error("该角色尚未绑定可用声音", 400)
            try:
                with session.operation_lock:
                    save_settings(english_name, {"tts": {"auto_read": data["auto_read"]}})
            except (OSError, ValueError, TypeError):
                return json_error("自动朗读设置保存失败，请重试", 500)
        try:
            response = jsonify({"available": available(session), "auto_read": auto_read_enabled(session)})
        except (OSError, ValueError, TypeError):
            return json_error("朗读设置读取失败，请重试", 500)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.post("/characters/<english_name>/speech")
    def read_message(english_name):
        request.max_content_length = 16 * 1024
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) - {"session_id", "message_id", "mode"}
                or not isinstance(data.get("message_id"), str) or not re.fullmatch(r"[a-f0-9]{64}", data["message_id"])
                or data.get("mode") not in ("auto", "manual")):
            return json_error("请选择当前会话中已完成的角色消息及朗读方式", 400)
        session = resolve_session(characters, english_name, allow_loaded=True)
        if not available(session):
            return json_error("该角色尚未绑定可用声音", 400)
        try:
            if data["mode"] == "auto" and not auto_read_enabled(session):
                return json_error("该角色已关闭自动朗读", 409)
            content = find_reply(session, data["message_id"])
            audio, cache = generate_speech(session, data["message_id"], content, data["mode"])
        except LookupError:
            return json_error("消息不存在或历史已变化，请刷新会话", 404)
        except (ValueError, TypeError):
            return json_error("该消息或声音配置暂时无法朗读，请检查正文及声音设置", 400)
        except Exception:
            # 厂商异常可能包含 Key、签名地址或请求内容，统一使用安全提示。
            return json_error("语音生成失败，请检查音色、模型、账号权限或网络后重试", 502)
        response = send_file(BytesIO(audio), mimetype="audio/wav", download_name="speech.wav", conditional=False)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Speech-Cache"] = cache
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
