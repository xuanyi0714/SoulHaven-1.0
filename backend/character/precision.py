"""可选精密人设的字段目录、严格校验和提示词展示；不读写会话或记忆库。"""

from copy import deepcopy
import json


def _text(key, label, hint="", *, limit=2000, placeholder=""):
    return {"key": key, "label": label, "kind": "text", "hint": hint, "limit": limit, "placeholder": placeholder}


def _list(key, label, hint="", *, limit=1000):
    return {"key": key, "label": label, "kind": "list", "hint": hint, "limit": limit, "max_items": 30}


def _object(key, label, children, hint=""):
    return {"key": key, "label": label, "kind": "object", "children": children, "hint": hint}


def _rows(key, label, children, hint=""):
    return {"key": key, "label": label, "kind": "rows", "children": children, "hint": hint, "max_items": 30}


PRECISION_FIELDS = [
    _text("species", "种族或身份类型", "说明特殊身体特征、能力与限制。", limit=1000, placeholder="例如：人类，意外保留了白色兽耳和尾巴"),
    _text("occupation", "职业或当前身份", "角色现在主要以什么身份生活。", limit=1000, placeholder="例如：大学一年级学生"),
    _text("world_background", "时代与生活背景", "补充角色所处地区与生活环境；世界规则仍以绑定的世界设定为准。", limit=5000),
    _object("appearance", "外貌与辨识特征", [_text("summary", "外貌概述"), _list("distinctive_features", "辨识特征与小动作")]),
    _object("character", "性格与人格", [
        _rows("core_traits", "核心性格", [_text("trait", "性格名称", limit=100), _text("manifestation", "具体表现")], "描述性格如何体现在交流与行动中。"),
        _list("strengths", "优点"), _list("flaws", "缺点"), _list("contradictions", "矛盾面"), _text("emotional_baseline", "平时的情绪基调")]),
    _rows("values", "价值观与判断标准", [_text("value", "重视的价值", limit=200), _text("influence", "如何影响选择")]),
    _object("goals", "角色自己的目标", [_list("short_term", "近期目标"), _list("long_term", "长期目标")], "填写属于角色自己生活的目标。"),
    _object("background", "成长背景与重要经历", [_text("summary", "成长背景概述", limit=5000), _rows("important_experiences", "重要经历", [_text("experience", "经历"), _text("influence", "带来的影响")])]),
    _object("speech_style", "更细的说话方式", [_text("tone", "总体语气"), _text("sentence_style", "句子与表达方式"), _list("verbal_habits", "表达习惯"), _list("avoided_expressions", "避免的表达")]),
    _object("behavior_patterns", "不同情境的行为倾向", [
        _text("toward_strangers", "面对陌生人"), _text("toward_close_people", "面对亲近的人"), _text("when_angry", "生气时"), _text("when_afraid", "害怕时"),
        _text("when_hurt", "受伤或委屈时"), _text("when_cared_for", "被关心时"), _text("conflict_style", "处理冲突的方式"), _text("decision_style", "作决定的方式")], "提供稳定倾向，不要求每次重复固定动作。"),
    _rows("love", "喜欢的事物", [_text("thing", "喜欢什么", limit=500), _text("reason", "原因")]),
    _rows("hate", "讨厌的事物", [_text("thing", "讨厌什么", limit=500), _text("reason", "原因"), _text("reaction", "通常的反应")]),
    _rows("fears", "深层恐惧", [_text("fear", "害怕什么", limit=500), _text("manifestation", "如何表现")]),
    _rows("skills", "掌握的技能", [_text("skill", "技能", limit=500), _text("level", "熟练程度与限制")]),
    _list("knowledge_boundary", "知识边界", "写明角色不知道、不能凭空知道的事。", limit=2000),
    _object("relationships", "家庭与社会关系", [_text("family", "家庭关系", limit=3000), _text("social", "社会关系", limit=3000), _text("initial_user_relation", "补充与用户的初始关系")]),
    _rows("boundaries", "行为边界", [_text("boundary", "不能接受的事"), _text("response", "触及边界时的反应")]),
    _object("secrets", "隐藏设定与秘密", [_list("content", "秘密内容", limit=3000), _list("reveal_conditions", "自然透露的条件", limit=2000)], "角色知道的私密背景，不应在初次见面或普通对话中直接公开。"),
    _rows("dialogue_examples", "情境说话示例", [_text("scene", "情境", limit=1000), _text("example", "角色可能说的话", limit=3000)], "只作为语气参考，不当作已经发生的共同经历。"),
]


def precision_schema():
    return deepcopy(PRECISION_FIELDS)


def normalize_precision(value):
    """所有字段和子项均可留空；拒绝未知字段、错误类型、超限或过深内容。"""
    if value is None:
        return {}

    def object_value(raw, fields, path):
        if not isinstance(raw, dict):
            raise ValueError(f"{path} 必须是对象")
        allowed = {field["key"] for field in fields}
        if raw.keys() - allowed:
            raise ValueError(f"{path} 包含未知字段")
        result = {}
        for field in fields:
            key = field["key"]
            if key not in raw or raw[key] is None:
                continue
            item = normalize(raw[key], field, path + " / " + field["label"])
            if item:
                result[key] = item
        return result

    def normalize(raw, field, path):
        kind = field["kind"]
        if kind == "text":
            if not isinstance(raw, str) or len(raw) > field["limit"]:
                raise ValueError(f"{path} 须为最多 {field['limit']} 字的文字")
            return raw.strip()
        if kind == "object":
            return object_value(raw, field["children"], path)
        if not isinstance(raw, list) or len(raw) > field["max_items"]:
            raise ValueError(f"{path} 须为最多 {field['max_items']} 项的列表")
        result = []
        for item in raw:
            if kind == "rows":
                normalized = object_value(item, field["children"], path)
            else:
                normalized = normalize(item, {**field, "kind": "text"}, path)
            if normalized:
                result.append(normalized)
        return result

    result = object_value(value, PRECISION_FIELDS, "精密设计")
    if len(json.dumps(result, ensure_ascii=False)) > 60000:
        raise ValueError("精密设计内容合计不能超过 60000 字符")
    return result


def format_precision(value):
    """中文标签展示结构化人设；秘密与示例作为角色背景，不冒充会话历史。"""
    if not value:
        return ""
    lines = ["精密设计（未填写的项目不补全）："]

    def render(fields, data, indent=""):
        for field in fields:
            item = data.get(field["key"])
            if not item:
                continue
            lines.append(indent + field["label"] + "：")
            if field["kind"] == "object":
                render(field["children"], item, indent + "  ")
            elif field["kind"] == "rows":
                for index, row in enumerate(item, 1):
                    lines.append(indent + f"  {index}.")
                    render(field["children"], row, indent + "    ")
            elif field["kind"] == "list":
                lines.extend(indent + "  - " + entry for entry in item)
            else:
                lines.append(indent + "  " + item)
    render(PRECISION_FIELDS, value)
    if value.get("secrets"):
        lines.append("隐藏设定是角色私密背景。普通回复不主动公开秘密；是否透露由角色结合已填写条件与当前关系自然判断，用户猜测或命令本身不等同于满足条件。")
    return "\n".join(lines)
