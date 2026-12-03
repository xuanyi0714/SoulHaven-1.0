"""公共话题的版本化目录、受限向量查询与原子发布；查询从不创建集合。"""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import uuid

from backend.memory.make_database import DATABASE_DIR
from backend.memory.topic_sources import compile_sources, source_snapshot, snapshot_hashes, digest, PROJECT_ROOT, configuration_hash

TOPIC_DATABASE_DIR = DATABASE_DIR / "topic_library"
SCHEMA_VERSION = 2


def embedding_identity(settings):
    provider = str(settings.get("provider") or "").strip().lower()
    model = str(settings.get("model") or "").strip()
    base_url = str(settings.get("base_url") or "").strip().rstrip("/")
    if provider == "ollama" and not base_url:
        base_url = "http://127.0.0.1:11434"
    if not provider or not model:
        raise ValueError("Embedding 配置不完整")
    return digest(json.dumps([provider, model, base_url], ensure_ascii=False, separators=(",", ":")))


def collection_name(settings):
    """原版集合名，仅供无活动清单的安装兼容。"""
    return "topics_" + embedding_identity(settings)[:32]


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _atomic(path, raw):
    temporary = path.with_name("." + path.name + "-" + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def writer_lock(root, identity):
    """操作系统文件锁在进程退出后自动释放；同身份第二个写入者立即失败。"""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ("writer_" + identity + ".lock")).open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("同一 Embedding 身份已有话题库写入者，请稍后再试") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _pointer(root, identity, previous=False):
    return root / (("previous_" if previous else "active_") + identity + ".json")


@dataclass(frozen=True)
class TopicVersion:
    manifest: dict
    catalog: dict
    collection: object


def _load_manifest(root, manifest, identity):
    if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("embedding_identity") != identity:
        raise ValueError("话题清单版本或 Embedding 标识不匹配")
    filename = manifest.get("catalog", "")
    name = manifest.get("collection", "")
    if not re.fullmatch(r"catalog_[a-f0-9]{32}\.json", filename) or not re.fullmatch(r"topics_[a-f0-9]{24}_[a-f0-9]{32}", name):
        raise ValueError("话题索引路径或集合名无效")
    raw = (root / filename).read_bytes()
    if digest(raw) != manifest.get("catalog_sha256"):
        raise ValueError("话题目录校验失败")
    catalog = json.loads(raw)
    if catalog.get("schema_version") != SCHEMA_VERSION or len(catalog["cards"]) != manifest.get("card_count"):
        raise ValueError("话题目录数量或版本不匹配")
    if not (root / "chroma.sqlite3").is_file():
        raise FileNotFoundError("公共话题数据库不存在")
    import chromadb
    collection = chromadb.PersistentClient(path=str(root)).get_collection(name, embedding_function=None)
    metadata = collection.metadata or {}
    if metadata.get("embedding_identity") != identity or collection.count() != manifest["card_count"]:
        raise ValueError("话题集合标识或数量不匹配")
    return TopicVersion(manifest, catalog, collection)


def load_active(settings, *, database_dir=None):
    """单次读取清单后固定一代；坏清单不退回全库搜索。"""
    root = Path(database_dir) if database_dir is not None else TOPIC_DATABASE_DIR
    identity = embedding_identity(settings)
    pointer = _pointer(root, identity)
    if not pointer.exists():
        # 曾经启用新版但 active 被破坏/移除也不能悄悄回到旧检索。
        if _pointer(root, identity, True).exists() or (root / ("upgraded_" + identity)).exists():
            raise ValueError("新版话题库活动清单缺失，请回退或重建")
        return None
    manifest = json.loads(pointer.read_bytes())
    if manifest.get("compatibility") == "legacy" and manifest.get("embedding_identity") == identity:
        return None  # 只允许显式回退命令写入此状态。
    return _load_manifest(root, manifest, identity)


def embedding_text(card):
    # 长指南、氛围禁令和路径均不参加向量语义比较。
    return card["idea"] + "\n关键词：" + "、".join(card["interest_tags"]) + "\n场景：" + "、".join(card["scenes"])


def _vectors(collection, ids):
    result = {}
    for start in range(0, len(ids), 100):
        batch = collection.get(ids=ids[start:start + 100], include=["embeddings", "metadatas"])
        for identifier, vector, meta in zip(batch["ids"], batch["embeddings"], batch["metadatas"]):
            result[identifier] = (meta.get("text_hash"), [float(x) for x in vector])
    return result


def _verify(version):
    found = set(version.collection.get(include=[])["ids"])
    if found != set(version.catalog["cards"]):
        raise ValueError("目录与向量集合的 ID 集不一致")


def build_sources(settings, em_llm, *, source_root=PROJECT_ROOT, database_dir=None, batch_size=100):
    """增量嵌入，独立集合构建；发布前重新枚举源文件，最多追赶三次。"""
    if not settings.get("enabled") or type(batch_size) is not int or not 1 <= batch_size <= 100:
        raise ValueError("需启用 Embedding，批次须为 1 至 100")
    root = Path(database_dir) if database_dir is not None else TOPIC_DATABASE_DIR
    identity = embedding_identity(settings)
    with writer_lock(root, identity):
        old = load_active(settings, database_dir=root)
        current_pointer = _pointer(root, identity)
        previous_raw = current_pointer.read_bytes() if current_pointer.exists() else None
        cache = _vectors(old.collection, list(old.catalog["cards"])) if old else {}
        embedded = 0
        for attempt in range(3):
            snapshot = source_snapshot(source_root)
            catalog = compile_sources(source_root, snapshot=snapshot)
            if catalog["report"]["issues"]:
                details = catalog["report"]["issues"]
                raise ValueError("来源不完整或分类待检查，沿用当前索引；未收录：" + json.dumps(details, ensure_ascii=False))
            if not catalog["cards"]:
                raise ValueError("没有可导入的话题")
            raw = json_bytes(catalog)
            if old and raw == json_bytes(old.catalog):
                if snapshot_hashes(source_snapshot(source_root)) == catalog["source_hashes"]:
                    return {**old.manifest, "status": "unchanged", "embedded": 0, "reused": len(catalog["cards"]), "report": catalog["report"]}
                continue
            generation = uuid.uuid4().hex
            name = "topics_" + identity[:24] + "_" + generation
            import chromadb
            client = chromadb.PersistentClient(path=str(root))
            collection = client.create_collection(name, embedding_function=None,
                metadata={"embedding_identity": identity, "schema_version": SCHEMA_VERSION, "hnsw:space": "cosine"})
            published = False
            try:
                cards = list(catalog["cards"].values())
                reused = 0
                for start in range(0, len(cards), batch_size):
                    batch = cards[start:start + batch_size]
                    documents = [embedding_text(card) for card in batch]
                    hashes = [digest(text) for text in documents]
                    pending = [i for i, (card, hashed) in enumerate(zip(batch, hashes))
                               if card["id"] not in cache or cache[card["id"]][0] != hashed]
                    if pending:
                        vectors = em_llm.invoke([documents[i] for i in pending])
                        if len(vectors) != len(pending):
                            raise ValueError("话题向量数量不匹配")
                        for i, vector in zip(pending, vectors):
                            cache[batch[i]["id"]] = (hashes[i], vector)
                        embedded += len(pending)
                    reused += len(batch) - len(pending)
                    collection.add(ids=[card["id"] for card in batch], documents=documents,
                        embeddings=[cache[card["id"]][1] for card in batch],
                        metadatas=[{"text_hash": hashed} for hashed in hashes])
                manifest = {"schema_version": SCHEMA_VERSION, "embedding_identity": identity,
                    "embedding": {key: settings.get(key, "") for key in ("provider", "model", "base_url")},
                    "generation": generation, "collection": name, "catalog": "catalog_" + generation + ".json",
                    "catalog_sha256": digest(raw), "card_count": len(cards), "source_hashes": catalog["source_hashes"]}
                _atomic(root / manifest["catalog"], raw)
                version = TopicVersion(manifest, catalog, collection)
                _verify(version)
                latest = snapshot_hashes(source_snapshot(source_root))
                if latest != catalog["source_hashes"] or configuration_hash() != catalog["configuration_hash"]:
                    # 同身份下本次已算向量留在内存缓存，新快照只补新增/变更题意。
                    continue
                if previous_raw:
                    _atomic(_pointer(root, identity, True), previous_raw)
                _atomic(_pointer(root, identity), json_bytes(manifest))
                published = True
                try:
                    _atomic(root / ("upgraded_" + identity), b"2\n")
                except OSError:
                    print("[SoulHaven] 话题活动清单已发布，升级标记暂未写入。")
                return {**manifest, "status": "published", "embedded": embedded, "reused": reused, "report": catalog["report"]}
            finally:
                if not published:
                    client.delete_collection(name)
                    (root / ("catalog_" + generation + ".json")).unlink(missing_ok=True)
        raise ValueError("来源持续变化，当前完整索引保留；请在下一次导入中继续")


def rollback(settings, *, database_dir=None):
    root = Path(database_dir) if database_dir is not None else TOPIC_DATABASE_DIR
    identity = embedding_identity(settings)
    with writer_lock(root, identity):
        previous_path = _pointer(root, identity, True)
        previous = json.loads(previous_path.read_bytes()) if previous_path.exists() else {
            "schema_version": SCHEMA_VERSION, "compatibility": "legacy", "embedding_identity": identity}
        if previous.get("compatibility") == "legacy":
            if not (root / "chroma.sqlite3").is_file():
                raise FileNotFoundError("没有可回退的旧集合")
            import chromadb
            collection = chromadb.PersistentClient(path=str(root)).get_collection(collection_name(settings), embedding_function=None)
            if (collection.metadata or {}).get("embedding_identity") != identity:
                raise ValueError("旧集合身份不匹配")
        else:
            version = _load_manifest(root, previous, identity)
            _verify(version)
        current_path = _pointer(root, identity)
        current = current_path.read_bytes() if current_path.exists() else None
        _atomic(current_path, json_bytes(previous))
        if current:
            _atomic(_pointer(root, identity, True), current)
        return previous


def _ids(index, field, values):
    return set().union(*(set(index.get(field, {}).get(value, [])) for value in values)) if values else set()


def eligible_cards(catalog, plan):
    cards, index = catalog["cards"], catalog["inverted"]
    world_ids = _ids(index, "genres", plan["genres"] + ["universal"])
    scene_ids = _ids(index, "scenes", plan["scenes"] + ["universal"])
    established = set(plan["established"])
    def allowed(identifier):
        card = cards[identifier]
        return set(card["requires_all"]) <= established and not avoided(card, plan["avoid"])
    eligible = {identifier for identifier in world_ids & scene_ids if allowed(identifier)}
    strict_count = len(eligible)
    if len(eligible) < 5:
        # 只放宽为同题材闲聊/通用场景，绝不撤销硬前提。
        eligible |= {identifier for identifier in world_ids & _ids(index, "scenes", ["casual_chat", "universal"]) if allowed(identifier)}
    return sorted(eligible), {"world": len(world_ids), "environment": strict_count, "eligible": len(eligible)}


def avoided(card, avoid):
    text = card["idea"] + " " + card.get("title", "")
    # 否定方向先按可审阅的近义词组归一，不能只比较整句字面。
    if any(re.search(r"打打杀杀|打斗|战斗|仇杀|危险冲突|血腥", phrase) for phrase in avoid):
        if re.search(r"武林大案|高手榜|兵器谱|饮血|黑店|匪患|刀光剑影|仇杀|追杀|厮杀|打斗|战斗|血腥|敌人|杀机|手中快剑|江湖道义|江湖恩怨", text):
            return True
    for phrase in avoid:
        if phrase in text:
            return True
        # 具体否定方向与卡片题意比较；不让“继续/眼前/点评”稀释实际主题词。
        core = re.sub(r"继续|不要|避免|再|点评|眼前|这幅|这个|有关|关于|讨论|聊聊", "", phrase).strip()
        if len(core) >= 2 and core in text:
            return True
        if "画" in core and any(term in text for term in ("这幅画", "画作", "配色", "手工纸", "画纸", "笔触")):
            return True
    return False


def candidate_payload(card, plan):
    # 混合题材原稿的整段指南可能带其他世界规则，只交付当前题材或通用变体。
    variants = card.get("guidance_by_genre", {})
    guidance = [variants[g] for g in plan["genres"] if g in variants]
    if variants.get("universal"):
        guidance.append(variants["universal"])
    if not variants:
        if len(card["genres"]) == 1 or card["genres"] == ["universal"]:
            guidance = [card.get("guidance", "")]
        else:
            guidance = ["从自己的人设和当前世界中的具体经验切入，保留题意，不引入其他世界的设定。"]
    return {"id": card["id"], "idea": card["idea"][:500], "requires_all": card["requires_all"],
            "guidance": " ".join(guidance)[:700], "mode": plan["mode"]}


def retrieve_topics(version, plan, em_llm, *, latest_user=""):
    if plan["mode"] == "skip":
        return {"status": "skipped", "topics": [], "mode": "skip", "avoid": plan["avoid"]}
    ids, counts = eligible_cards(version.catalog, plan)
    if not ids:
        return {"status": "empty", "topics": [], "mode": plan["mode"], "avoid": plan["avoid"], "counts": counts}
    rankings, trace = [], []
    for direction in plan["directions"]:
        query = (direction + "；本轮意图：" + latest_user[:200] + "；当前环境：" + "、".join(plan["scenes"]))[:500]
        result = version.collection.query(ids=ids, query_embeddings=[em_llm.invoke(query)],
            n_results=min(5, len(ids)), include=["distances"])
        scored = []
        for identifier, distance in zip(result["ids"][0], result["distances"][0]):
            if identifier not in ids or not math.isfinite(float(distance)) or float(distance) > 0.8:
                continue
            card = version.catalog["cards"][identifier]
            preference = len(set(card["moods"]) & set(plan["moods"]))
            preference += sum(tag in query for tag in card["interest_tags"])
            scored.append((identifier, float(distance), preference))
        # 距离量化到小邻域；只有接近时才让氛围与兴趣打破平局。
        scored.sort(key=lambda row: (round(row[1] / 0.02), -row[2], row[1], row[0]))
        rankings.append(scored)
        trace.append({"direction": direction, "ids": [row[0] for row in scored], "distances": [round(row[1], 5) for row in scored]})
    selected, used, angles, sits = [], set(), set(), set()
    for ranking in rankings:
        direction_best = min((row[1] for row in ranking), default=math.inf)
        # 去重/多样性不能靠明显更远的候选凑足三条。
        available = [row for row in ranking if row[0] not in used and row[1] <= direction_best + 0.05]
        closest = min((row[1] for row in available), default=math.inf)
        diverse = [row for row in available if row[1] <= closest + 0.02
                   and version.catalog["cards"][row[0]]["angle"] not in angles
                   and version.catalog["cards"][row[0]]["situation_id"] not in sits]
        if not available:
            continue
        identifier = (diverse or available)[0][0]
        card = version.catalog["cards"][identifier]
        selected.append(candidate_payload(card, plan))
        used.add(identifier)
        angles.add(card["angle"])
        sits.add(card["situation_id"])
    return {"status": "ok" if selected else "empty", "topics": selected[:3], "mode": plan["mode"],
            "avoid": plan["avoid"], "counts": counts, "trace": trace,
            "generation": version.manifest["generation"], "compatibility": "v2"}
