"""聊天附件的接收、列表和移除接口；不解析文件，不修改消息或模型请求。"""

from tempfile import TemporaryFile

from flask import jsonify, request
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.formparser import FormDataParser

from backend.file_reading.storage import MAX_FILE_BYTES, UploadLimitError, UploadStorage


def register_file_upload_routes(api, characters, resolve_session, storage=None):
    storage = storage if storage is not None else UploadStorage()

    class FileUploadParser(FormDataParser):
        """multipart 接收阶段也使用文件读取模块的临时目录。"""

        def __init__(self, **kwargs):
            kwargs["stream_factory"] = lambda **_: TemporaryFile(dir=storage.temporary_root)
            super().__init__(**kwargs)

    def error(message, status):
        return jsonify({"error": message}), status

    @api.route("/characters/<english_name>/attachments", methods=["GET", "POST"])
    def chat_attachments(english_name):
        request.max_content_length = MAX_FILE_BYTES + 64 * 1024
        request.max_form_parts = 1
        request.max_form_memory_size = 128 * 1024
        request.form_data_parser_class = FileUploadParser
        session = resolve_session(characters, english_name)
        try:
            if request.method == "GET":
                response = jsonify({"files": storage.list_files(english_name, session.session_id)})
                response.headers["Cache-Control"] = "no-store"
                return response
            if request.mimetype != "multipart/form-data":
                return error("请使用文件上传表单", 400)
            if set(request.files) != {"file"} or len(request.files.getlist("file")) != 1 or request.form:
                return error("每次请求请选择一个文件", 400)
            file = request.files["file"]
            channel = request.args.get("channel", "down")
            if channel not in ("up", "down"):
                return error("channel 必须是 up 或 down", 400)
            with session.operation_lock:
                result = storage.save(file.stream, file.filename, file.content_type, english_name, session.session_id, channel=channel)
            return jsonify({"file": result}), 201
        except (UploadLimitError, RequestEntityTooLarge):
            return error("单个文件最多 20MB，每个会话最多暂存 10 个文件", 413)
        except (ValueError, BadRequest):
            return error("上传失败，请检查文件名和上传表单", 400)
        except OSError:
            return error("暂存文件失败，请检查临时目录是否可写", 500)

    @api.delete("/characters/<english_name>/attachments/<upload_id>")
    def remove_chat_attachment(english_name, upload_id):
        session = resolve_session(characters, english_name)
        try:
            with session.operation_lock:
                storage.delete(upload_id, english_name, session.session_id)
            return jsonify({"deleted": True})
        except FileNotFoundError:
            return error("附件不存在或不属于当前会话", 404)
        except OSError:
            return error("附件移除失败，请稍后重试", 500)
