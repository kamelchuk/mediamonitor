"""Пошуковий шар.

OpenSearchBackend — бойовий: індекс матеріалів + перколятор тем (кожен новий
матеріал одразу перевіряється на всі теми).
LocalBackend — для розробки й тестів без OpenSearch: перевіряє теми в Python.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from mm.config import get_settings
from mm.query import FormsMap, TopicQuery, match_tokens, to_opensearch
from mm.text import tokenize

ANALYSIS = {
    "char_filter": {
        "apostrophes": {
            "type": "mapping",
            "mappings": ["’=>'", "ʼ=>'", "‘=>'", "`=>'", "´=>'"],
        }
    },
    "analyzer": {
        "mm_exact": {
            "type": "custom",
            "char_filter": ["apostrophes"],
            "tokenizer": "standard",
            "filter": ["lowercase"],
        }
    },
}

DOC_PROPS = {
    "content": {"type": "text", "analyzer": "mm_exact"},
    "title": {"type": "text", "analyzer": "mm_exact"},
    "kind": {"type": "keyword"},      # media | telegram
    "source_id": {"type": "integer"},
    "url": {"type": "keyword", "index": False},
    "published_at": {"type": "date"},
}


@dataclass
class Doc:
    id: str
    source_id: int
    kind: str
    url: str
    title: str
    text: str
    published_at: datetime

    @property
    def content(self) -> str:
        return f"{self.title}\n{self.text}"


@dataclass
class TopicSpec:
    id: int
    query: TopicQuery
    forms: FormsMap
    kinds: set[str]


class LocalBackend:
    def __init__(self) -> None:
        self.topics: dict[int, TopicSpec] = {}
        self.docs: dict[str, Doc] = {}

    async def ensure_indices(self) -> None:
        pass

    async def put_topic(self, t: TopicSpec) -> None:
        self.topics[t.id] = t

    async def delete_topic(self, topic_id: int) -> None:
        self.topics.pop(topic_id, None)

    async def index_doc(self, d: Doc) -> None:
        self.docs[d.id] = d

    async def percolate(self, d: Doc) -> list[int]:
        toks = tokenize(d.content)
        return [t.id for t in self.topics.values()
                if d.kind in t.kinds and match_tokens(t.query, toks, t.forms)]

    async def search(self, q: TopicQuery, forms: FormsMap, kinds: set[str],
                     since: datetime | None = None, size: int = 20) -> tuple[int, list[str]]:
        hits = [d for d in self.docs.values()
                if d.kind in kinds and (since is None or d.published_at >= since)
                and match_tokens(q, tokenize(d.content), forms)]
        hits.sort(key=lambda d: d.published_at, reverse=True)
        return len(hits), [d.id for d in hits[:size]]

    async def close(self) -> None:
        pass


class OpenSearchBackend:
    def __init__(self) -> None:
        from opensearchpy import AsyncOpenSearch

        s = get_settings()
        auth = (s.opensearch_user, s.opensearch_password) if s.opensearch_user else None
        self.client = AsyncOpenSearch(hosts=[s.opensearch_url], http_auth=auth, timeout=30)
        self.docs_index = f"{s.index_prefix}-docs"
        self.topics_index = f"{s.index_prefix}-topics"

    async def ensure_indices(self) -> None:
        if not await self.client.indices.exists(index=self.docs_index):
            await self.client.indices.create(index=self.docs_index, body={
                "settings": {"analysis": ANALYSIS, "number_of_replicas": 0},
                "mappings": {"properties": DOC_PROPS},
            })
        if not await self.client.indices.exists(index=self.topics_index):
            await self.client.indices.create(index=self.topics_index, body={
                "settings": {"analysis": ANALYSIS, "number_of_replicas": 0},
                "mappings": {"properties": {
                    **DOC_PROPS,
                    "query": {"type": "percolator"},
                    "topic_id": {"type": "integer"},
                }},
            })

    async def put_topic(self, t: TopicSpec) -> None:
        await self.client.index(index=self.topics_index, id=str(t.id), refresh=True, body={
            "topic_id": t.id, "query": to_opensearch(t.query, t.forms, t.kinds)})

    async def delete_topic(self, topic_id: int) -> None:
        await self.client.delete(index=self.topics_index, id=str(topic_id), ignore=[404])

    async def index_doc(self, d: Doc) -> None:
        await self.client.index(index=self.docs_index, id=d.id, body=self._body(d))

    def _body(self, d: Doc) -> dict:
        return {"content": d.content, "title": d.title, "kind": d.kind,
                "source_id": d.source_id, "url": d.url,
                "published_at": d.published_at.isoformat()}

    async def percolate(self, d: Doc) -> list[int]:
        res = await self.client.search(index=self.topics_index, body={
            "size": 1000, "_source": ["topic_id"],
            "query": {"percolate": {"field": "query", "document": self._body(d)}},
        })
        return [h["_source"]["topic_id"] for h in res["hits"]["hits"]]

    async def search(self, q: TopicQuery, forms: FormsMap, kinds: set[str],
                     since: datetime | None = None, size: int = 20) -> tuple[int, list[str]]:
        query = to_opensearch(q, forms, kinds)
        if since:
            query["bool"].setdefault("filter", []).append(
                {"range": {"published_at": {"gte": since.isoformat()}}})
        res = await self.client.search(index=self.docs_index, body={
            "size": size, "_source": False, "query": query, "track_total_hits": True,
            "sort": [{"published_at": "desc"}],
        })
        return res["hits"]["total"]["value"], [h["_id"] for h in res["hits"]["hits"]]

    async def close(self) -> None:
        await self.client.close()


_backend = None


def backend():
    global _backend
    if _backend is None:
        _backend = OpenSearchBackend() if get_settings().opensearch_url else LocalBackend()
    return _backend
