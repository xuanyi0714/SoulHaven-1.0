"""交互距离读取/手动纠正接口，以及按会话隔离的手机壁纸接口。"""

from __future__ import annotations

from io import BytesIO
from urllib.parse import quote

from flask import Response, jsonify, request, send_file
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.formparser import FormDataParser

from backend.api.sessions import resolve_session
from backend.character.state import normalize_interaction
from backend.character.wallpaper import (
    MAX_WALLPAPER_BYTES,
    delete_wallpaper,
    save_wallpaper,
    wallpaper_path,
)
from backend.chat.interaction import can_auto_judge, set_manual_distance
from backend.chat.outputs import VALID_DISTANCES


class _WallpaperUploadParser(FormDataParser):
    """使用内存接收壁纸上传，避免 Werkzeug 写入用户临时目录。"""

    def __init__(self, **kwargs):
        kwargs["stream_factory"] = lambda **_: BytesIO()
        super().__init__(**kwargs)


def register_phone_routes(api, characters, json_error):
    @api.route("/characters/<english_name>/interaction-distance", methods=["GET", "PUT"])
    def interaction_distance(english_name):
        session = resolve_session(characters, english_name, allow_loaded=True)
        if request.method == "GET":
            with session.operation_lock:
                info = normalize_interaction(session.state.get("interaction"))
                mode = "auto" if can_auto_judge(session) else "manual"
            response = jsonify({
                "session_id": session.session_id,
                "distance": info["distance"],
                "mode": mode,
            })
            response.headers["Cache-Control"] = "no-store"
            return response

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("distance") not in VALID_DISTANCES:
            return json_error("distance 必须是 near 或 far", 400)
        try:
            result = set_manual_distance(session, data["distance"])
        except (ValueError, OSError):
            return json_error("当前距离保存失败，请检查历史档案后重试", 500)
        response = jsonify(result)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.route("/characters/<english_name>/phone/wallpaper", methods=["GET", "PUT", "DELETE"])
    def phone_wallpaper(english_name):
        session = resolve_session(characters, english_name, allow_loaded=True)
        if request.method == "GET":
            try:
                path = wallpaper_path(session.english_name, session.session_id)
                if not path.is_file():
                    return Response("", status=204, headers={"Cache-Control": "no-store"})
                response = send_file(path, mimetype="image/png", conditional=False)
                response.headers["Cache-Control"] = "no-store"
                response.headers["X-Content-Type-Options"] = "nosniff"
                return response
            except (ValueError, OSError):
                return json_error("手机壁纸无法读取", 404)

        if request.method == "DELETE":
            try:
                delete_wallpaper(session)
            except (ValueError, OSError):
                return json_error("恢复默认白底失败，请重试", 500)
            response = jsonify({"has_wallpaper": False, "url": ""})
            response.headers["Cache-Control"] = "no-store"
            return response

        request.max_content_length = MAX_WALLPAPER_BYTES + 256 * 1024
        request.max_form_parts = 2
        request.max_form_memory_size = 64 * 1024
        request.form_data_parser_class = _WallpaperUploadParser
        try:
            if request.mimetype != "multipart/form-data":
                return json_error("请使用表单上传壁纸文件", 400)
            if "file" not in request.files or set(request.files) != {"file"} or len(request.files.getlist("file")) != 1:
                return json_error("请选择一张壁纸图片", 400)
            uploaded = request.files["file"]
            raw = uploaded.stream.read(MAX_WALLPAPER_BYTES + 1)
            if len(raw) > MAX_WALLPAPER_BYTES:
                return json_error("手机壁纸不能超过 10MB", 413)
            version = save_wallpaper(session, raw)
            url = (
                f"/api/characters/{quote(session.english_name)}/phone/wallpaper"
                f"?session_id={quote(session.session_id)}&v={version}"
            )
            response = jsonify({"has_wallpaper": True, "url": url})
            response.headers["Cache-Control"] = "no-store"
            return response
        except RequestEntityTooLarge:
            return json_error("手机壁纸不能超过 10MB", 413)
        except (ValueError, BadRequest) as exc:
            return json_error(str(exc), 400)
        except OSError:
            return json_error("手机壁纸保存失败，请重试", 500)
