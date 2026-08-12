import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KnowledgeSnippet:
    source: str
    excerpt: str
    score: int


class KeywordKnowledgeRetriever:
    """为 Agent 策略上下文提供小而可检查的检索基线。"""

    def __init__(self, knowledge_dir: Path | None = None) -> None:
        backend_dir = Path(__file__).resolve().parents[2]
        self.knowledge_dir = knowledge_dir or backend_dir / "knowledge"

    def search(self, query: str, limit: int) -> list[KnowledgeSnippet]:
        query_terms = set(re.findall(r"[a-z0-9]{3,}", query.lower()))
        snippets: list[KnowledgeSnippet] = []
        for path in self.knowledge_dir.glob("*.md"):
            content = path.read_text(encoding="utf-8")
            score = sum(term in content.lower() for term in query_terms)
            if score:
                snippets.append(
                    KnowledgeSnippet(
                        source=path.name,
                        excerpt=content[:1000],
                        score=score,
                    )
                )
        return sorted(snippets, key=lambda item: item.score, reverse=True)[:limit]
