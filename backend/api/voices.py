"""真实音色列表、创建候选、固定文本试听、保留和云端删除接口。"""

import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import re
import threading
import uuid

from flask import jsonify, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.formparser import FormDataParser

from backend.character.create_voice import VOICE_PREVIEW_TEXT, design_with_text, clone_with_audio
from backend.TTS.factory import build_tts, normalize_tts_settings
from backend.tts_llms.catalog import PROVIDERS, PROTOCOLS, presets, connection_info
from backend.tts_llms.common import wav_audio

VOICE_ROOT = Path(__file__).resolve().parents[2] / "voices"
MAX_AUDIO_BYTES = 10 * 1024 * 1024


def voice_binding_settings(identifier, voice_root=None):
    """从服务器本机档案复制已保留声音配置；不把 Key 交给浏览器。"""
    root = Path(voice_root) if voice_root is not None else VOICE_ROOT
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError("请选择已经试听并保留的声音")
    directory = root / identifier
    path = directory / "record.json"
    try:
        if root.is_symlink() or directory.is_symlink() or directory.resolve().parent != root.resolve() or path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("id") != identifier or record.get("state") != "kept":
            raise ValueError
        extension = record.get("preview_format", "wav")
        if extension not in {"wav", "mp3"}:
            raise ValueError
        preview = directory / ("preview." + extension)
        if preview.is_symlink() or not preview.is_file():
            raise ValueError
        settings = deepcopy(record["tts"])
        if settings.pop("api_key_encoding", None) != "base64":
            raise ValueError
        settings["api_key"] = base64.b64decode(settings["api_key"], validate=True).decode("utf-8")
        settings["voice_id"] = record["voice_id"]
        settings["voice_record_id"] = identifier
        return normalize_tts_settings(settings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
        raise ValueError("所选声音不存在、尚未保留或配置无效，请刷新声音列表") from None


class _VoiceUploadParser(FormDataParser):
    def __init__(self, **kwargs):
        kwargs["stream_factory"] = lambda **_: BytesIO()
        super().__init__(**kwargs)


def register_voice_routes(api, voice_root=None):
    root = Path(voice_root) if voice_root is not None else VOICE_ROOT
    locks = {}
    guard = threading.Lock()

    def error(message, code):
        return jsonify({"error": message}), code

    def directory(identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("音色记录不存在")
        path = root / identifier
        if root.is_symlink() or path.is_symlink() or path.resolve().parent != root.resolve():
            raise ValueError("音色记录路径无效")
        return path

    def lock_for(identifier):
        directory(identifier)
        with guard:
            return locks.setdefault(identifier, threading.RLock())

    def read(identifier):
        path = directory(identifier) / "record.json"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError("音色记录不存在")
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("id") != identifier or record.get("state") not in {"pending", "kept"}:
            raise ValueError("音色记录无效")
        if any(not isinstance(record.get(key), str) for key in ("name", "prefix", "voice_id", "model", "provider", "method", "category", "description", "created_at")):
            raise ValueError("音色资料无效")
        return record

    def write(record):
        path = directory(record["id"])
        path.mkdir(parents=True, exist_ok=True)
        target = path / "record.json"
        if target.is_symlink():
            raise ValueError("音色记录路径无效")
        temporary = path / ("." + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    def public(record):
        fields = ("id", "name", "prefix", "voice_id", "model", "provider", "method", "category", "description", "created_at", "state")
        result = {key: record.get(key) for key in fields}
        result["preview_text"] = VOICE_PREVIEW_TEXT
        preview = preview_path(record)
        result["has_preview"] = preview.is_file() and not preview.is_symlink()
        result["audio_url"] = f"/api/voices/{record['id']}/audio" if result["has_preview"] else None
        result["can_delete_cloud"] = connection_info(record["tts"])["cloud_delete"]
        result["protocol"] = connection_info(record["tts"])["protocol"]
        result["synthesis"] = deepcopy(record.get("tts", {}).get("synthesis", {}))
        return result

    def preview_path(record):
        extension = record.get("preview_format", "wav")
        if extension not in {"wav", "mp3"}:
            raise ValueError("试听格式无效")
        return directory(record["id"]) / ("preview." + extension)

    def tts_for(record):
        settings = deepcopy(record["tts"])
        if settings.pop("api_key_encoding", None) != "base64":
            raise ValueError("音色连接配置无效")
        try:
            settings["api_key"] = base64.b64decode(settings["api_key"], validate=True).decode("utf-8")
        except (ValueError, UnicodeError):
            raise ValueError("音色连接配置无效") from None
        tts = build_tts(settings)
        if tts is None:
            raise ValueError("音色连接配置已关闭")
        return tts

    def connection(data):
        if not isinstance(data, dict):
            raise ValueError("语音服务配置必须是对象")
        for key, limit in (("model", 128), ("api_key", 4096)):
            if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key].strip()) > limit:
                raise ValueError(f"请填写有效的 {key}")
        return normalize_tts_settings({"enabled": True, "provider": data.get("provider", "aliyun"),
            "model": data["model"], "api_key": data["api_key"], "base_url": data.get("base_url", ""),
            "speaker_id": data.get("speaker_id", ""), "synthesis": data.get("synthesis"), "protocol": data.get("protocol", "")})

    def account_voices(tts, model):
        # show() 面向整个账号；必须核对 target_model，不能按 ID 前缀猜测兼容性。
        items = tts.show()
        return [{"voice_id": item["voice_id"], "name": str(item.get("name") or item["voice_id"])[:30],
                 "category": "unknown", "source": "account", "status": item.get("status"),
                 "model": model} for item in items if item.get("target_model") == model
                and item.get("status") in {"OK", "DEPLOYING"}]

    @api.get("/voices/capabilities")
    def voice_capabilities():
        return jsonify({"version": 4, "providers": list(PROVIDERS), "provider_settings": deepcopy(PROVIDERS), "protocols": deepcopy(PROTOCOLS),
                        "methods": ["design", "clone", "existing"], "account_voices": True,
                        "unavailable": {"kimi": "未核实官方独立 TTS 接口", "ollama": "未核实官方 TTS HTTP 接口", "other": "泛指兼容服务，须按实际语音协议接入", "claude_other": "Claude 消息兼容协议不等同于语音合成协议"}})

    @api.get("/voices")
    def voice_list():
        if root.is_symlink():
            return error("音色目录无效", 500)
        voices = []
        if root.is_dir():
            for child in root.iterdir():
                if not re.fullmatch(r"[a-f0-9]{32}", child.name):
                    continue
                try:
                    with lock_for(child.name):
                        voices.append(public(read(child.name)))
                except (OSError, ValueError, KeyError):
                    continue
        response = jsonify({"voices": sorted(voices, key=lambda v: v["created_at"], reverse=True), "preview_text": VOICE_PREVIEW_TEXT})
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.get("/voices/presets")
    def voice_presets():
        try:
            provider = request.args.get("provider", "aliyun")
            connection_info({"provider": provider, "protocol": request.args.get("protocol", "")})
            return jsonify({"voices": presets(provider, request.args.get("model", ""), request.args.get("protocol", "")), "preview_text": VOICE_PREVIEW_TEXT})
        except ValueError as exc:
            return error(str(exc), 400)

    @api.post("/voices/existing")
    def voice_existing():
        request.max_content_length = 8192
        try:
            settings = connection(request.get_json(silent=True))
            info = connection_info(settings)
            tts = build_tts(settings)
            if info.get("lookup"):
                data = request.get_json(silent=True)
                if settings["model"] != "seed-icl-2.0":
                    return error("查询豆包账号克隆音色请使用 seed-icl-2.0", 400)
                identifier = data.get("voice_id", "")
                match = tts.tts_model.lookup_voice(identifier)
                items = [{key: match.get(key) for key in ("voice_id", "name", "status")} | {"category": "unknown", "source": "account", "model": settings["model"]}] if match["status"] in {"OK", "DEPLOYING"} else []
            elif info["account_voices"]:
                items = account_voices(tts, settings["model"])
            else:
                return error("该服务未提供账号自定义音色列表，请使用内置声线", 400)
            response = jsonify({"voices": items})
            response.headers["Cache-Control"] = "no-store"
            return response
        except ValueError as exc:
            return error(str(exc), 400)
        except RuntimeError as exc:
            return error(str(exc), 502)

    @api.post("/voices")
    def voice_create():
        request.max_content_length = MAX_AUDIO_BYTES + 65536
        audio = None
        try:
            if request.mimetype == "multipart/form-data":
                request.form_data_parser_class = _VoiceUploadParser
                request.max_form_parts = 2
                data = json.loads(request.form.get("data", ""))
                if set(request.files) != {"audio"} or len(request.files.getlist("audio")) != 1:
                    return error("请上传一份参考音频", 400)
                uploaded = request.files["audio"]
                extension = Path(uploaded.filename or "").suffix.lower()
                if extension not in {".wav", ".mp3", ".m4a"}:
                    return error("参考音频只支持 WAV、MP3 或 M4A", 400)
                content = uploaded.stream.read(MAX_AUDIO_BYTES + 1)
                if not content or len(content) > MAX_AUDIO_BYTES:
                    return error("参考音频不能为空，且不能超过 10MB", 400)
                mime = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}[extension]
                audio = f"data:{mime};base64," + base64.b64encode(content).decode("ascii")
            else:
                data = request.get_json(silent=True)
        except RequestEntityTooLarge:
            return error("参考音频不能超过 10MB", 413)
        except (ValueError, UnicodeError):
            return error("音色资料必须是 JSON 对象", 400)
        if not isinstance(data, dict):
            return error("音色资料必须是 JSON 对象", 400)
        method = data.get("method", "design")
        if not isinstance(method, str) or method not in {"design", "clone", "builtin", "existing"}:
            return error("请选择文字设计、声音克隆或选择已有声线", 400)
        existing = method in {"builtin", "existing"}
        fields = (("model", 128), ("api_key", 4096)) if existing else (("name", 30), ("prefix", 10), ("model", 128), ("api_key", 4096))
        for field, limit in fields:
            if not isinstance(data.get(field), str) or not data[field].strip() or len(data[field].strip()) > limit:
                return error(f"请填写有效的 {field}", 400)
        if not existing and not re.fullmatch(r"[A-Za-z0-9]{1,10}", data["prefix"]):
            return error("音色标识须为 1–10 位英文字母或数字", 400)
        if (method == "clone") != (audio is not None):
            return error("只有声音克隆接收且需要参考音频", 400)
        prompt = data.get("voice_prompt", "")
        if not isinstance(prompt, str) or len(prompt.strip()) > 500 or (method == "design" and not prompt.strip()):
            return error("请填写 1–500 字的声音描述", 400)
        category = data.get("category", "unknown")
        if not isinstance(category, str) or category not in {"female", "male", "unknown"}:
            return error("声线类别无效", 400)
        try:
            settings = connection(data)
            info = connection_info(settings)
            if ("existing" if existing else method) not in info["methods"]:
                return error("该提供商不支持此音色获取方式", 400)
            if method == "clone" and extension.lstrip(".") not in info["extensions"]:
                return error("该提供商参考音频仅支持 " + " / ".join(info["extensions"]).upper(), 400)
            if method == "design" and len(prompt.strip()) > info.get("prompt_limit", 500):
                return error(f"该提供商声音描述最多 {info['prompt_limit']} 字", 400)
            reference_text = data.get("reference_text", "")
            if not isinstance(reference_text, str) or len(reference_text) > 2000:
                return error("参考音频原文最多 2000 字", 400)
            if method == "clone" and info.get("reference_text_required") and not reference_text.strip():
                return error("请填写参考音频中的准确原文", 400)
            tts = build_tts(settings)
            if existing:
                source = "builtin" if method == "builtin" else data.get("voice_source")
                if source not in {"builtin", "account"}:
                    return error("请选择有效的已有声线来源", 400)
                if source == "builtin":
                    catalog = presets(settings["provider"], settings["model"], settings["protocol"])
                elif info.get("lookup") and settings["model"] == "seed-icl-2.0":
                    match = tts.tts_model.lookup_voice(data.get("voice_id"))
                    catalog = [dict(match, category="unknown")] if match["status"] in {"OK", "DEPLOYING"} else []
                elif info["account_voices"]:
                    catalog = account_voices(tts, settings["model"])
                else:
                    return error("该服务不支持查询账号音色", 400)
                selected = next((v for v in catalog if v["voice_id"] == data.get("voice_id")), None)
                if selected is None:
                    return error("所选声线不属于当前账号或不适用于当前模型，请重新读取选择", 400)
                display_name = data.get("name") or selected["name"]
                if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 30:
                    return error("音色名称不能超过 30 字", 400)
                data = dict(data, name=display_name, prefix="")
                category = selected["category"]
                method = "builtin" if source == "builtin" else "existing"
                prompt = info["name"] + ("内置声线，仅在本机保存选择与调音参数。" if source == "builtin" else "账号已有音色，仅在本机保存选择，不重新创建或接管云端音色。")
                created = {"voice_id": selected["voice_id"]}
            else:
                clone_options = {"reference_text": reference_text.strip()} if info["protocol"] in {"siliconflow", "zhipu", "volcengine"} else {}
                created = design_with_text(tts, prompt.strip(), data["prefix"]) if method == "design" else clone_with_audio(tts, audio, data["prefix"], **clone_options)
        except ValueError as exc:
            return error(str(exc), 400)
        except RuntimeError as exc:
            return error(str(exc), 502)
        settings["voice_id"] = created["voice_id"]
        settings["api_key"] = base64.b64encode(settings["api_key"].encode("utf-8")).decode("ascii")
        settings["api_key_encoding"] = "base64"
        record = {"id": uuid.uuid4().hex, "name": data["name"].strip(), "prefix": data["prefix"], "provider": settings["provider"], "model": settings["model"], "voice_id": created["voice_id"], "method": method, "category": category, "description": prompt.strip(), "state": "pending", "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"), "tts": settings}
        if created.get("preview_url"):
            record["creation_preview_url"] = created["preview_url"]
        try:
            write(record)
        except (OSError, ValueError):
            message = "已有声线的本地选择保存失败。" if existing else "云端音色已创建，但本地记录失败，请按完整 ID 核对云端音色。"
            return jsonify({"error": message, "voice_id": created["voice_id"]}), 500
        return jsonify({"voice": public(record)}), 201

    @api.post("/voices/<identifier>/preview")
    def voice_preview(identifier):
        try:
            with lock_for(identifier):
                record = read(identifier)
                path = preview_path(record)
                if path.is_symlink():
                    raise ValueError("试听文件路径无效")
                if not path.is_file():
                    tts = tts_for(record)
                    if record["method"] != "builtin":
                        match = tts.tts_model.lookup_voice(record["voice_id"]) if connection_info(record["tts"]).get("lookup") else next((v for v in tts.show() if v["voice_id"] == record["voice_id"]), None)
                        if match is None:
                            return error("云端未找到该音色，请核对完整音色 ID", 404)
                        if record["method"] == "existing" and match.get("target_model") != record["model"]:
                            return error("该账号音色不适用于当前模型，请重新读取选择", 409)
                        if match.get("status") == "DEPLOYING":
                            return jsonify({"pending": True, "message": "音色正在审核，稍后可重试试听。", "voice": public(record)}), 202
                        if match.get("status") != "OK":
                            return error("该音色当前不可合成，请核对云端状态。", 409)
                    demo_only = connection_info(record["tts"])["protocol"] == "volcengine" and record["method"] in {"design", "clone"}
                    if demo_only:
                        # 后付费音色此处不可 invoke，否则会产生槽位转正费。
                        audio = tts.tts_model.download_preview(match.get("demo_audio") or record.get("creation_preview_url"))
                    else:
                        audio = tts.invoke(VOICE_PREVIEW_TEXT, record["voice_id"])
                    if audio[:4] == b"RIFF":
                        audio = wav_audio(audio)
                        record["preview_format"] = "wav"
                    elif demo_only and len(audio) > 128 and (audio.startswith(b"ID3") or (audio[0] == 255 and audio[1] & 224 == 224)):
                        record["preview_format"] = "mp3"
                    else:
                        raise RuntimeError("试听服务返回无效音频，未保存")
                    path = preview_path(record)
                    temporary = path.with_suffix(".tmp")
                    try:
                        temporary.write_bytes(audio)
                        temporary.replace(path)
                    finally:
                        temporary.unlink(missing_ok=True)
                    record.pop("creation_preview_url", None)
                    write(record)
                return jsonify({"voice": public(record)})
        except (ValueError, KeyError):
            return error("音色记录或连接配置无效", 404)
        except RuntimeError as exc:
            return error(str(exc), 502)
        except OSError:
            return error("试听文件保存失败，可重试或删除该音色。", 500)

    @api.get("/voices/<identifier>/audio")
    def voice_audio(identifier):
        try:
            with lock_for(identifier):
                record = read(identifier)
                path = preview_path(record)
                if path.is_symlink() or not path.is_file():
                    return error("请先生成试听音频", 404)
                # 先读取快照并释放磁盘文件，避免 Windows 播放连接占用文件而阻碍删除。
                extension = record.get("preview_format", "wav")
                response = send_file(BytesIO(path.read_bytes()), mimetype="audio/mpeg" if extension == "mp3" else "audio/wav", download_name="voice-preview." + extension, conditional=True)
                response.headers["Cache-Control"] = "no-store"
                return response
        except (OSError, ValueError, KeyError):
            return error("试听音频不存在", 404)

    @api.post("/voices/<identifier>/keep")
    def voice_keep(identifier):
        try:
            with lock_for(identifier):
                record = read(identifier)
                if not public(record)["has_preview"]:
                    return error("请先完成试听，再保留音色", 409)
                record["state"] = "kept"
                write(record)
                return jsonify({"voice": public(record)})
        except (ValueError, KeyError):
            return error("音色记录不存在", 404)
        except OSError:
            return error("音色保留失败，请重试", 500)

    @api.delete("/voices/<identifier>")
    def voice_delete(identifier):
        try:
            with lock_for(identifier):
                record = read(identifier)
                remote_owned = record["method"] not in {"builtin", "existing"}
                cloud_delete = connection_info(record["tts"])["cloud_delete"]
                if remote_owned and cloud_delete:
                    tts_for(record).delete(record["voice_id"])
                record["state"] = "deleted"
                write(record)
                path = directory(identifier)
                for name in ("preview.wav", "preview.mp3", "record.json"):
                    (path / name).unlink(missing_ok=True)
                try:
                    path.rmdir()
                except OSError:
                    pass
                return jsonify({"deleted": True, "voice_id": record["voice_id"], "remote_deleted": remote_owned and cloud_delete,
                                "message": "已移出本机；云端音色仍在，请在豆包语音控制台管理。" if remote_owned and not cloud_delete else ""})
        except (ValueError, KeyError):
            return error("音色记录不存在", 404)
        except RuntimeError as exc:
            return error(str(exc), 502)
        except OSError:
            return error("云端删除可能已完成，本地记录清理失败，请核对云端 ID", 500)
