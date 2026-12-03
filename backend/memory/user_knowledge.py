"""角色共用的用户详细认识：description.json 为源，独立集合按需检索。"""

import hashlib
import math
import re
from contextlib import contextmanager

from backend.memory.chromadb_init import create_chroma_client, get_chroma_client_dir
from backend.memory.world import _clear, _restore, _snapshot

COLLECTION_NAME = "user_knowledge"
BASIC_LIMIT = 3000
DETAIL_LIMIT = 60000
CHUNK_SIZE = 1000


def validate_user_knowledge(basic=None, detailed=None):
    for name, value, limit in (("基本认识", basic, BASIC_LIMIT), ("详细认识", detailed, DETAIL_LIMIT)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"角色对用户的{name}必须是文字")
        if isinstance(value, str) and len(value.strip()) > limit:
            raise ValueError(f"角色对用户的{name}不能超过 {limit} 字")


def source_hash(text):
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()


def split_details(text):
    """按标题及段落拆分，长段再限长；只检索相关块，不整段注入提示词。"""
    chunks, heading = [], ""
    for paragraph in re.split(r"\n\s*\n|(?=^#{1,6}\s)", (text or "").strip(), flags=re.MULTILINE):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        lines = paragraph.splitlines()
        if re.match(r"^#{1,6}\s", lines[0]):
            heading = lines[0]
            paragraph = "\n".join(lines[1:]).strip()
            if not paragraph:
                chunks.extend(heading[start:start + CHUNK_SIZE] for start in range(0, len(heading), CHUNK_SIZE))
                continue
        room = max(1, CHUNK_SIZE - len(heading[:200]) - 1)
        for start in range(0, len(paragraph), room):
            chunks.append((heading[:200] + "\n" + paragraph[start:start + room]).strip())
    return chunks


@contextmanager
def user_knowledge_update(character, detailed):
    """显式创建/编辑时同步索引；外层保存源文件失败时恢复旧索引。"""
    validate_user_knowledge(detailed=detailed)
    from backend.chat.get_character import load_settings
    settings = load_settings(character.english_name) or {}
    embedding = settings.get("embedding") or {}
    enabled = isinstance(embedding, dict) and embedding.get("enabled", False)
    texts = split_details(detailed) if enabled else []
    vectors = []
    if texts:
        character.ensure_models()
        if character.em_llm is None:
            raise RuntimeError("用户详细认识无法建立索引，请检查记忆模型；原有资料已保留")
        try:
            for start in range(0, len(texts), 16):
                batch = texts[start:start + 16]
                embedded = character.em_llm.invoke(batch)
                if (len(embedded) != len(batch) or any(not len(vector) or any(not math.isfinite(float(value)) for value in vector) for vector in embedded)):
                    raise ValueError("向量格式无效")
                vectors.extend(embedded)
            if any(len(vector) != len(vectors[0]) for vector in vectors):
                raise ValueError("向量维度不一致")
        except Exception:
            raise RuntimeError("用户详细认识向量化失败，原有资料已保留") from None
    client = create_chroma_client(character.english_name)
    existing = {item.name if hasattr(item, "name") else str(item) for item in client.list_collections()}
    created = COLLECTION_NAME not in existing
    metadata = {"memory_type": COLLECTION_NAME, "source": "description.json:user_detailed_knowledge", "source_hash": source_hash(detailed)}
    collection = (client.create_collection(name=COLLECTION_NAME, embedding_function=None, metadata=metadata) if created
                  else client.get_collection(COLLECTION_NAME, embedding_function=None))
    snapshot = None if created else _snapshot(collection)
    old_metadata = collection.metadata
    if snapshot is not None and vectors and snapshot["ids"]:
        if len(snapshot["embeddings"][0]) != len(vectors[0]):
            raise ValueError("用户认识索引与当前 Embedding 维度不一致，未修改")
    try:
        _clear(collection)
        for start in range(0, len(texts), 16):
            end = min(start + 16, len(texts))
            collection.add(ids=[f"u{index + 1}" for index in range(start, end)], documents=texts[start:end], embeddings=vectors[start:end])
        collection.modify(metadata=metadata)
        yield
    except Exception:
        try:
            if created:
                client.delete_collection(COLLECTION_NAME)
            else:
                _restore(collection, snapshot)
                collection.modify(metadata=old_metadata or {"memory_type": COLLECTION_NAME})
        except Exception:
            raise RuntimeError("用户详细认识保存失败且旧索引恢复失败；源文件保留，请检查后重试") from None
        raise


def rebuild_user_knowledge(character):
    with character.operation_lock, user_knowledge_update(character, character.user_detailed_knowledge):
        pass


def query_user_knowledge(character, question):
    """只打开角色共用集合，无会话遗忘概率，不补建缺失集合。"""
    if not isinstance(question, str) or not question.strip():
        return {"status": "invalid_question", "message": "请输入需要了解的用户信息。", "records": []}
    if not character.user_detailed_knowledge:
        return {"status": "empty", "message": "尚未填写用户详细认识，不要编造用户经历。", "records": []}
    with character.operation_lock:
        try:
            if character.em_llm is None:
                return {"status": "disabled", "message": "未启用或无法使用记忆模型，暂不能检索用户详细认识。", "records": []}
            directory = get_chroma_client_dir(character.english_name)
            if not directory.is_dir() or not (directory / "chroma.sqlite3").is_file():
                return {"status": "missing_database", "message": "用户认识索引不存在，不会自动创建。", "records": []}
            import chromadb
            collection = chromadb.PersistentClient(path=str(directory)).get_collection(COLLECTION_NAME, embedding_function=None)
            if (collection.metadata or {}).get("source_hash") != source_hash(character.user_detailed_knowledge):
                return {"status": "stale", "message": "用户认识索引与源资料不一致，请在角色档案中重新保存详细认识。", "records": []}
            count = collection.count()
            if not count:
                return {"status": "empty", "message": "用户认识索引尚无可检索内容。", "records": []}
            result = collection.query(query_embeddings=[character.em_llm.invoke(question.strip())], n_results=min(5, count), include=["documents", "distances"])
            records = []
            for identifier, document, distance in zip(result["ids"][0], result["documents"][0], result["distances"][0]):
                if isinstance(document, str) and document.strip() and math.isfinite(float(distance)):
                    records.append({"id": identifier, "text": document, "distance": float(distance)})
            records.sort(key=lambda record: record["distance"])
            for number, record in enumerate(records, 1):
                record["number"] = number
            return {"status": "ok", "message": "这是该角色共用的用户资料；距离越小越相关，仍需筛选。", "records": records}
        except Exception as exc:
            print(f"[SoulHaven] 用户认识查询失败：{type(exc).__name__}")
            return {"status": "query_error", "message": "用户认识索引缺失或服务异常，不要当作确定的用户经历。", "records": []}
