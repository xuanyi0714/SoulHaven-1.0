"""公共话题工具薄入口：主动与自动共用世界规划和受限检索。"""

import math

from backend.memory.topic_index import TOPIC_DATABASE_DIR, collection_name, embedding_identity

TOPIC_LIMIT = 8  # 仅旧安装兼容，v2 每方向最多5条，最终最多3条。


def legacy_search(settings, em_llm, query):
    """仅没有活动清单的旧安装使用全库检索，并明确标记兼容状态。"""
    if not (TOPIC_DATABASE_DIR / "chroma.sqlite3").is_file():
        return {"status": "missing_database", "topics": [], "compatibility": "legacy_missing"}
    import chromadb
    collection = chromadb.PersistentClient(path=str(TOPIC_DATABASE_DIR)).get_collection(collection_name(settings), embedding_function=None)
    if (collection.metadata or {}).get("embedding_identity") != embedding_identity(settings):
        return {"status": "incompatible", "topics": [], "compatibility": "legacy"}
    count = collection.count()
    if not count:
        return {"status": "empty", "topics": [], "compatibility": "legacy"}
    result = collection.query(query_embeddings=[em_llm.invoke(query)], n_results=min(TOPIC_LIMIT, count), include=["documents", "distances"])
    topics = [text for text, distance in zip(result["documents"][0], result["distances"][0])
              if isinstance(text, str) and text.strip() and math.isfinite(float(distance))]
    return {"status": "ok" if topics else "empty", "topics": topics, "compatibility": "legacy_unfiltered"}


class TopicSearchTool:
    name = "search_topics"

    def call(self, character, query=""):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
            return {"status": "invalid_query", "message": "话题检索描述须为1至500字。", "topics": []}
        try:
            from backend.world.topic_planner import select_topics
            # 正常聊天入口在工具通知/附件内容进入 working 之前设置干净快照。
            request = getattr(character, "_topic_request", None)
            if request is None:
                return {"status": "unavailable", "message": "缺少本轮真实请求快照。", "topics": []}
            if hasattr(character, "_topic_outcome"):
                return character._topic_outcome
            outcome = select_topics(request, query.strip())
            character._topic_outcome = outcome
            return outcome
        except Exception as exc:
            print(f"[SoulHaven] 话题检索不可用：{type(exc).__name__}")
            return {"status": "unavailable", "message": "话题规划或公共库暂不可用。", "topics": []}

