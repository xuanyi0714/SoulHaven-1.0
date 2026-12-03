"""会话列表/新建接口及请求会话解析；省略 ID 仅兼容到 default。"""

from flask import abort, jsonify, request

from backend.chat.session import list_sessions, validate_session_id
from backend.character.session_transfer import export_session, import_session, MAX_TRANSFER_BYTES
from werkzeug.exceptions import RequestEntityTooLarge


def resolve_session(characters, english_name, *, allow_loaded=False):
    character = characters.get(english_name)
    if character is None:
        abort(jsonify_error("角色不存在", 404))
    data = request.get_json(silent=True)
    body_id = data.get("session_id", "default") if isinstance(data, dict) else "default"
    session_id = request.args.get("session_id", body_id)
    if request.args.get("session_id") is not None and isinstance(data, dict) and "session_id" in data and session_id != body_id:
        abort(jsonify_error("会话 ID 不一致", 400))
    try:
        validate_session_id(session_id)
        # 已提交回复的语音请求可读取已加载会话，不等待整组分段模型调用结束。
        if allow_loaded and session_id in character.sessions:
            return character.sessions[session_id]
        return character.get_session(session_id)
    except FileNotFoundError:
        abort(jsonify_error("会话不存在或文件缺失", 404))
    except (ValueError, TypeError, OSError):
        abort(jsonify_error("会话加载失败，请检查会话文件；原文件已保留", 400))


def jsonify_error(message, code):
    response = jsonify({"error": message})
    response.status_code = code
    return response


def register_session_routes(api, characters):
    @api.post("/characters/<english_name>/sessions/export")
    def export_current_session(english_name):
        session = resolve_session(characters, english_name)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify_error("请求体必须是 JSON 对象", 400)
        try:
            return jsonify(export_session(session, data.get("name"))), 201
        except FileExistsError:
            return jsonify_error("已存在同名的聊天记录，请换一个名字", 409)
        except (ValueError, UnicodeError):
            return jsonify_error("导出失败：请检查名称是否合法，以及当前会话文件是否完整；单份导出最多 64MB", 400)
        except OSError:
            return jsonify_error("无法保存导出文件，请检查导出文件夹是否可写", 500)

    @api.post("/characters/<english_name>/sessions/import")
    def import_chat_session(english_name):
        character = characters.get(english_name)
        if character is None:
            return jsonify_error("角色不存在", 404)
        request.max_content_length = MAX_TRANSFER_BYTES + 64 * 1024
        request.max_form_parts = 1
        try:
            if request.mimetype != "multipart/form-data" or set(request.files) != {"file"} or len(request.files.getlist("file")) != 1:
                return jsonify_error("请选择一份灵栖导出的 Markdown 聊天记录", 400)
            file = request.files["file"]
            if not str(file.filename or "").lower().endswith(".md"):
                return jsonify_error("只支持导入 .md 会话文件", 400)
            content = file.stream.read(MAX_TRANSFER_BYTES + 1)
            return jsonify(import_session(character, content)), 201
        except RequestEntityTooLarge:
            return jsonify_error("文件过大，请选择不超过 64MB 的 Markdown 文件", 413)
        except (ValueError, TypeError):
            return jsonify_error("无法导入：请使用完整的灵栖会话导出 Markdown；原有会话未覆盖", 400)
        except RuntimeError as exc:
            if str(exc).startswith("导入失败，新会话残留"):
                return jsonify_error(str(exc), 500)
            return jsonify_error("导入失败，原有会话未覆盖，请检查文件和记忆模型后重试", 500)
        except Exception:
            return jsonify_error("导入失败，原有会话未覆盖，请检查文件和记忆库后重试", 500)

    @api.route("/characters/<english_name>/sessions", methods=["GET", "POST"])
    def sessions(english_name):
        character = characters.get(english_name)
        if character is None:
            return jsonify_error("角色不存在", 404)
        try:
            if request.method == "POST":
                data = request.get_json(silent=True)
                if not isinstance(data, dict):
                    return jsonify_error("请求体必须是 JSON 对象", 400)
                session = character.new_chat(data.get("description"))
                return jsonify({"session": session.info}), 201
            response = jsonify({"sessions": list_sessions(character)})
            response.headers["Cache-Control"] = "no-store"
            return response
        except (ValueError, TypeError):
            return jsonify_error("会话名称须为 1–100 字；若原有会话无法读取，请检查文件是否完整", 400)
        except Exception:
            return jsonify_error("会话操作失败，原有会话已保留，请检查文件或记忆库后重试", 500)
