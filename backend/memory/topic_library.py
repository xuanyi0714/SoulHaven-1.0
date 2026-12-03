"""显式将 JSONL 或 Markdown 话题导入公共 ChromaDB；聊天检索从不创建集合。"""

import argparse
import json
from pathlib import Path

from backend.memory.topic_index import TOPIC_DATABASE_DIR, collection_name, embedding_identity


def read_topics(paths):
    """导入前校验全部源文件，ID 不允许重复。"""
    records = []
    seen = set()
    for path in paths:
        with Path(path).open(encoding="utf-8-sig") as source:
            for number, line in enumerate(source, 1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{path}:{number} 不是有效的 JSON") from exc
                if not isinstance(item, dict):
                    raise ValueError(f"{path}:{number} 必须是 JSON 对象")
                for key in ("id", "topic", "description", "category", "approach"):
                    if not isinstance(item.get(key), str) or not item[key].strip():
                        raise ValueError(f"{path}:{number} 缺少非空字符串字段 {key}")
                for key in ("tags", "mood", "relationship"):
                    if not isinstance(item.get(key), list) or not item[key] or any(not isinstance(x, str) or not x.strip() for x in item[key]):
                        raise ValueError(f"{path}:{number} 的 {key} 必须是非空字符串数组")
                item_id = item["id"].strip()
                if item_id in seen:
                    raise ValueError(f"{path}:{number} 的 ID 重复：{item_id}")
                seen.add(item_id)
                records.append(item)
    if not records:
        raise ValueError("没有可导入的话题")
    return records


def topic_document(item):
    text = ("话题：" + item["topic"].strip() + "\n说明：" + item["description"].strip()
            + "\n分类：" + item["category"].strip() + "；标签：" + "、".join(item["tags"])
            + "；情绪：" + "、".join(item["mood"]) + "；关系：" + "、".join(item["relationship"])
            + "；方式：" + item["approach"].strip())
    for key, label in (("situation", "适用情境"), ("world", "世界类型"), ("atmosphere", "氛围"), ("guidance", "演绎参考")):
        if item.get(key):
            text += "\n" + label + "：" + item[key]
    return text


def import_topics(paths, settings, em_llm, *, batch_size=100, records=None):
    """不覆盖已有 ID；失败时保留已成功导入的批次，源文件不变。"""
    records = read_topics(paths) if records is None else records
    if type(batch_size) is not int or not 1 <= batch_size <= 100:
        raise ValueError("导入批次必须为 1 至 100")
    if not isinstance(settings, dict) or not settings.get("enabled"):
        raise ValueError("角色未启用 Embedding")
    identity = embedding_identity(settings)
    import chromadb
    client = chromadb.PersistentClient(path=str(TOPIC_DATABASE_DIR))
    name = collection_name(settings)
    existing = {entry.name if hasattr(entry, "name") else str(entry) for entry in client.list_collections()}
    if name in existing:
        collection = client.get_collection(name, embedding_function=None)
        if (collection.metadata or {}).get("embedding_identity") != identity:
            raise ValueError("现有集合的 Embedding 标识不匹配")
    else:
        collection = client.create_collection(name, embedding_function=None, metadata={"embedding_identity": identity})
    ids = [item["id"].strip() for item in records]
    for start in range(0, len(ids), batch_size):
        if collection.get(ids=ids[start:start + batch_size], include=[])['ids']:
            raise ValueError("话题 ID 已存在；未覆盖现有内容。请从源文件移除已导入的 ID 后重试。")
    imported = 0
    for start in range(0, len(records), batch_size):
        batch = records[start:start + batch_size]
        documents = [topic_document(item) for item in batch]
        metadata = [{key: (json.dumps(item[key], ensure_ascii=False) if isinstance(item[key], list) else item[key].strip())
                     for key in ("category", "tags", "mood", "relationship", "approach")} for item in batch]
        try:
            vectors = em_llm.invoke(documents)
            collection.add(ids=[item["id"].strip() for item in batch], documents=documents,
                           embeddings=vectors, metadatas=metadata)
        except Exception as exc:
            raise RuntimeError(f"导入中断；本次已完成 {imported} 条，已成功的批次予以保留。") from exc
        imported += len(batch)
    return imported


def main():
    parser = argparse.ArgumentParser(description="使用指定角色的 Embedding 配置导入公共话题 JSONL 或 Markdown")
    parser.add_argument("--character", help="已有角色英文名；离线预览不需要")
    parser.add_argument("--guide", help="Markdown 话题指南，与策略库关联导入")
    parser.add_argument("--build-sources", action="store_true", help="按素材目录编译并原子发布新版话题库")
    parser.add_argument("--preview", action="store_true", help="仅解析素材与分类，不联网、不打开数据库")
    parser.add_argument("--source-root", type=Path, help="素材所在项目根目录，默认本项目")
    parser.add_argument("--report", type=Path, help="将来源盘点和问题写入 JSON 报告")
    parser.add_argument("--rollback", action="store_true", help="回退此 Embedding 身份的上一完整版本；首次升级可回退旧集合")
    parser.add_argument("files", nargs="*", help="原有 JSONL 文件或配合 --guide 使用的 Markdown")
    args = parser.parse_args()
    from backend.runtime import configure_runtime_paths
    configure_runtime_paths()
    if args.preview:
        from backend.memory.topic_sources import compile_sources, PROJECT_ROOT
        catalog = compile_sources(args.source_root or PROJECT_ROOT)
        report = catalog["report"]
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report["issues"] else 0
    if not args.character:
        parser.error("导入或回退需要 --character；--preview 可离线运行")
    if sum((args.build_sources, args.rollback, bool(args.files))) != 1:
        parser.error("请选择 --build-sources、--rollback 或旧格式文件之一")
    from backend.chat.get_character import load_settings
    from backend.embedding_llms.em_main import EmLLM
    from backend.embedding_llms.factory import build_embeddings
    settings = (load_settings(args.character) or {}).get("embedding") or {}
    if not settings.get("enabled"):
        raise ValueError("角色未启用 Embedding")
    if args.rollback:
        from backend.memory.topic_index import rollback
        result = rollback(settings)
        print("已回退话题库：" + result.get("generation", result.get("compatibility", "")))
        return 0
    model = EmLLM(build_embeddings(settings))
    if args.build_sources:
        from backend.memory.topic_index import build_sources
        from backend.memory.topic_sources import PROJECT_ROOT
        result = build_sources(settings, model, source_root=args.source_root or PROJECT_ROOT)
        if args.report:
            args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"话题库 {result['status']}：{result['card_count']} 张卡；新增/变更向量 {result['embedded']}，复用 {result['reused']}。")
        print("版本：" + result["generation"])
        return 0
    records = None
    if args.guide:
        if len(args.files) != 1:
            raise ValueError("Markdown 导入只接受一份策略库和 --guide 指定的指南")
        from backend.memory.topic_sources import read_markdown_topics
        records = read_markdown_topics(args.files[0], args.guide)
    count = import_topics(args.files, settings, model, records=records)
    print(f"成功导入 {count} 条话题。")


if __name__ == "__main__":
    try:
        raise SystemExit(main() or 0)
    except Exception as exc:
        # 提供商异常可能含凭据；仅输出本模块自行构造的明确错误。
        if isinstance(exc, (ValueError, RuntimeError)) and exc.__cause__ is None:
            print(f"导入失败：{exc}")
        elif isinstance(exc, RuntimeError) and str(exc).startswith("导入中断；"):
            print(str(exc))
        else:
            print(f"导入失败：{type(exc).__name__}；请检查输入文件及 Embedding 配置。")
        raise SystemExit(1) from None
