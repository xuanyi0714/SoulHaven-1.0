"""从一次只读快照编译公共话题；不联网、不改原稿，报告未识别定义。"""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from backend.memory.topic_taxonomy import classify

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = Path("backend/world/topic_library")
MAPPINGS = Path(__file__).with_name("topic_mappings.json")
SIT = re.compile(r"^#{3,4}\s+\[(SIT-\d+)\]\s+(?!~)([^\n]+)", re.M)
TOP = re.compile(r"^\s*-\s+\*\*\[(TOP-\d+)\]\*\*\s*【([^】]+)】([^\n]*)", re.M)
GUIDE_TOP = re.compile(r"^\s*-\s+\*\*\[(TOP-\d+)\]\s+思维方向\*\*[:：]\s*([^\n]+)", re.M)
GUIDE_SIT = re.compile(r"^\s*-\s+\*\*\[(SIT-\d+)\s+[^\n]*?\]\*\*[:：]\s*([^\n]+)", re.M)


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode("utf-8")).hexdigest()


def discover_sources(root=PROJECT_ROOT):
    root = Path(root).resolve()
    library = root / SOURCE_DIR
    sections = library
    if root != PROJECT_ROOT and not library.is_dir():
        # --source-root 也能读取迁移前导出的整套项目素材。
        library, sections = root, root / "backend/character"
    paths = [library / name for name in ("topics_library.md", "topics_examples.md") if (library / name).is_file()]
    for directory in (sections / "topics", sections / "examples"):
        paths.extend(directory.glob("*.md"))
        paths.extend(directory.glob("*.jsonl"))
    return sorted(paths)


def source_snapshot(root=PROJECT_ROOT):
    root = Path(root).resolve()
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in discover_sources(root)}


def snapshot_hashes(snapshot):
    return {name: digest(content) for name, content in sorted(snapshot.items())}


def configuration_hash():
    return digest(MAPPINGS.read_bytes() + Path(__file__).with_name("topic_taxonomy.py").read_bytes())


def _field(block, *names):
    for name in names:
        match = re.search(r"^-\s+\*\*" + re.escape(name) + r"\*\*[:：]\s*(.*)$", block, re.M)
        if match:
            return match.group(1).strip()
    return ""


def _guides(text):
    """只采逐条思维方向或 SIT 汇总，不把全局禁令/人设指针变成角色指令。"""
    by_top, by_sit = {}, {}
    for pattern, target in ((GUIDE_TOP, by_top), (GUIDE_SIT, by_sit)):
        for match in pattern.finditer(text):
            identifier, value = match.groups()
            if identifier in target:
                raise ValueError(f"指南定义重复 {identifier}，行 {text.count(chr(10), 0, match.start()) + 1}")
            target[identifier] = value.strip()
    for match in re.finditer(r"^\s*-\s+\*\*\[TOP-\d+\]", text, re.M):
        if not GUIDE_TOP.match(text, match.start()):
            raise ValueError(f"未识别的指南定义，行 {text.count(chr(10), 0, match.start()) + 1}")
    headings = list(SIT.finditer(text))
    for i, heading in enumerate(headings):
        block = text[heading.end():headings[i + 1].start() if i + 1 < len(headings) else len(text)]
        value = _field(block, "🧭 破题思维方向")
        if value:
            by_sit.setdefault(heading[1], value)
    return by_top, by_sit


def parse_markdown(text, guide=""):
    """解析正文定义，不把元数据中的 ID 区间、引用和指南计数。"""
    by_top, by_sit = _guides(guide)
    headings = list(SIT.finditer(text))
    for candidate in re.finditer(r"^(?:#{1,6}\s+)?\[SIT-\d+\]\s+(?![ \t]*~)", text, re.M):
        if not SIT.match(text, candidate.start()):
            raise ValueError(f"未识别的情境标题，行 {text.count(chr(10), 0, candidate.start()) + 1}")
    seen, records, covered = set(), [], set()
    for i, heading in enumerate(headings):
        sit, title = heading.groups()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        block = text[heading.end():end]
        topics = list(TOP.finditer(block))
        if not topics:
            raise ValueError(f"{sit} 无完整话题定义，行 {text.count(chr(10), 0, heading.start()) + 1}")
        world = _field(block, "适用世界观", "环境与世界观")
        keywords = _field(block, "向量检索触发词", "触发条件与向量检索词")
        for ordinal, topic in enumerate(topics):
            identifier, name, description = topic.groups()
            if identifier in seen:
                raise ValueError(f"{identifier} 重复定义，行 {text.count(chr(10), 0, heading.end() + topic.start()) + 1}")
            seen.add(identifier)
            line = text.count("\n", 0, heading.end() + topic.start()) + 1
            guidance = by_top.get(identifier, "")
            if not guidance and sit in by_sit:
                parts = by_sit[sit].split(" → ")
                guidance = parts[ordinal] if len(parts) == len(topics) else by_sit[sit]
            records.append({"id": identifier, "situation_id": sit, "situation": title.strip(),
                            "topic": name.strip(), "description": description.strip(), "world": world,
                            "keywords": [x.strip() for x in re.split(r"[、,，;；]", keywords) if x.strip()],
                            "guidance": guidance, "line": line})
            covered.add(heading.end() + topic.start())
    candidates = list(re.finditer(r"^\s*-\s+\*\*\[TOP-\d+\]", text, re.M))
    if len(candidates) != len(records):
        for candidate in candidates:
            if candidate.start() not in covered:
                raise ValueError(f"未识别的话题定义，行 {text.count(chr(10), 0, candidate.start()) + 1}")
        raise ValueError("话题定义覆盖不完整")
    if not records:
        raise ValueError("未发现正文话题定义，行 1")
    allowed = {"适用世界观", "环境与世界观", "向量检索触发词", "触发条件与向量检索词", "氛围张力锁", "候选话题方向"}
    for match in re.finditer(r"^-\s+\*\*([^*\n]+)\*\*[:：]", text, re.M):
        if match[1] not in allowed:
            raise ValueError(f"未识别字段 {match[1]}，行 {text.count(chr(10), 0, match.start()) + 1}")
    return records


def _namespace(name, text):
    path = Path(name)
    if path.name == "topics_library.md" and path.parent.name != "topics":
        return "legacy"
    marker = re.search(r"`ATM-(\d+)`", text)
    # 没有 ATM 标识的自定义专题沿用原相对文件名生成的 ID。
    stable_name = (Path("backend/character/topics") / path.name).as_posix()
    return "atm" + marker[1] if marker else "src_" + digest(stable_name)[:12]


def compile_sources(root=PROJECT_ROOT, *, snapshot=None, mappings=None):
    root = Path(root)
    snapshot = source_snapshot(root) if snapshot is None else snapshot
    mappings = json.loads(MAPPINGS.read_text(encoding="utf-8-sig")) if mappings is None else mappings
    cards, inventory, issues = {}, [], []
    for name, raw in sorted(snapshot.items()):
        path = Path(name)
        if path.parent.name == "examples" or (path.name == "topics_examples.md" and path.parent.name != "topics"):
            continue
        guide_path = (path.parent.parent / "examples" / path.name if path.parent.name == "topics"
                      else path.with_name("topics_examples.md"))
        row = {"path": name, "sha256": digest(raw), "situations": 0, "topics": 0, "missing_guidance": 0}
        inventory.append(row)
        try:
            text = raw.decode("utf-8-sig")
            guide = snapshot.get(guide_path.as_posix(), b"").decode("utf-8-sig")
            namespace = _namespace(name, text)
            if name.endswith(".jsonl"):
                records = []
                for number, line in enumerate(text.splitlines(), 1):
                    if line.strip():
                        item = json.loads(line)
                        if not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key].strip()
                            for key in ("id", "category", "topic", "description")):
                            raise ValueError(f"JSONL 字段类型无效，行 {number}")
                        if not isinstance(item.get("tags"), list) or any(not isinstance(tag, str) or not tag.strip() for tag in item["tags"]):
                            raise ValueError(f"JSONL tags 必须是字符串数组，行 {number}")
                        records.append({"id": item["id"], "situation_id": item["category"],
                                        "topic": item["topic"], "description": item["description"],
                                        "situation": item.get("situation", item["category"]), "world": item.get("world", ""),
                                        "keywords": item["tags"], "guidance": item.get("guidance", ""), "line": number})
            else:
                records = parse_markdown(text, guide)
            file_cards = {}
            for item in records:
                identifier = namespace + ":" + item["id"]
                sit = namespace + ":" + item["situation_id"]
                situation_override = mappings.get("situations", {}).get(sit, {})
                topic_override = mappings.get("topics", {}).get(identifier, {})
                override = {**situation_override, **topic_override}
                try:
                    tags = classify(item["situation"], item["world"], item["topic"] + " " + item["description"],
                                    situation_overrides=situation_override, overrides=topic_override)
                except ValueError as exc:
                    issues.append({"path": name, "line": item["line"], "id": identifier, "reason": str(exc)})
                    continue
                if identifier in cards or identifier in file_cards:
                    issues.append({"path": name, "line": item["line"], "id": identifier, "reason": "命名空间内 ID 冲突"})
                    continue
                file_cards[identifier] = {"id": identifier, "situation_id": sit,
                    "idea": (item["description"] or item["topic"]).strip(), "title": item["topic"],
                    "situation": item["situation"], **tags, "interest_tags": item["keywords"],
                    "guidance": item["guidance"], "source_refs": [name + "#" + item["id"]],
                    "source_line": item["line"], "aliases": [], "atmosphere": namespace}
                file_cards[identifier].update({key: value for key, value in override.items()
                    if key in ("idea", "interest_tags", "guidance_by_genre")})
            row.update(situations=len({x["situation_id"] for x in records}), topics=len(records),
                       missing_guidance=sum(not x["guidance"] for x in records))
            cards.update(file_cards)
        except (ValueError, KeyError, UnicodeError) as exc:
            line_match = re.search(r"行\s+(\d+)", str(exc))
            issues.append({"path": name, "line": int(line_match[1]) if line_match else 1, "reason": str(exc)})
    aliases = {}
    for old, new in mappings.get("aliases", {}).items():
        if old not in cards and new not in cards:
            continue  # --source-root 可编译不含该专题的独立素材快照。
        if old not in cards or new not in cards:
            issues.append({"path": MAPPINGS.name, "line": 1, "id": old, "reason": "别名源或目标不存在：" + new})
            continue
        source = cards.pop(old)
        cards[new]["aliases"].append(old)
        cards[new]["source_refs"].extend(source["source_refs"])
        aliases[old] = new
    titles = {}
    for card in cards.values():
        titles.setdefault(card["title"], []).append(card["id"])
    inverted = {field: {} for field in ("genres", "scenes", "requires_all", "moods")}
    for card in cards.values():
        for field in inverted:
            for value in card[field]:
                inverted[field].setdefault(value, []).append(card["id"])
    report = {"sources": [{"path": name, "sha256": digest(raw), "bytes": len(raw),
                           "title": raw.decode("utf-8-sig", errors="replace").splitlines()[0] if raw else ""}
                          for name, raw in sorted(snapshot.items())],
              "inventory": inventory, "issues": issues,
              "duplicate_titles": [ids for ids in titles.values() if len(ids) > 1], "aliases": aliases,
              "card_count": len(cards), "situation_count": len({x["situation_id"] for x in cards.values()}),
              "missing_guidance": sum(not x["guidance"] for x in cards.values()),
              "genres": dict(Counter(g for c in cards.values() for g in c["genres"])),
              "scenes": dict(Counter(g for c in cards.values() for g in c["scenes"])),
              "atmospheres": dict(Counter(c["atmosphere"] for c in cards.values()))}
    return {"schema_version": 2, "cards": cards, "inverted": inverted, "report": report,
            "source_hashes": snapshot_hashes(snapshot),
            "configuration_hash": configuration_hash(),
            "mapping_hash": digest(json.dumps(mappings, ensure_ascii=False, sort_keys=True))}


def read_markdown_topics(library, guide):
    """保留旧 CLI 记录格式，取消固定四条及指南必需的限制。"""
    path = Path(guide) if guide else None
    records = parse_markdown(Path(library).read_text(encoding="utf-8-sig"), path.read_text(encoding="utf-8-sig") if path and path.is_file() else "")
    return [{**r, "category": r["situation_id"], "tags": r["keywords"] or [r["situation"]],
             "mood": ["依据当前场景"], "relationship": ["依据当前关系"], "approach": "按人设自主选择"} for r in records]

