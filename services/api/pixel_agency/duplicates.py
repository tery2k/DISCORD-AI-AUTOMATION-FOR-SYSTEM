"""Advisory duplicate matching; never merges or suppresses reports automatically."""
from __future__ import annotations
import re
from difflib import SequenceMatcher
from collections import Counter

_STOP = {"the", "and", "for", "with", "this", "that", "from", "when", "then", "have", "has", "was", "are", "not", "but", "into", "app", "bug", "issue"}

def _tokens(value: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (value or "").casefold())
    return [w for w in words if len(w) > 1 and w not in _STOP]

def _jaccard(a: str, b: str) -> float:
    aa, bb = set(_tokens(a)), set(_tokens(b))
    return len(aa & bb) / len(aa | bb) if aa and bb else 0.0

def similarity_score(title_a: str, desc_a: str, title_b: str, desc_b: str) -> float:
    title = 0.65 * max(_jaccard(title_a, title_b), SequenceMatcher(None, title_a.casefold(), title_b.casefold()).ratio())
    desc = 0.35 * _jaccard(desc_a, desc_b)
    return round(title + desc, 4)

def find_similar_reports(target: dict, candidates: list[dict], *, threshold: float = 0.32, limit: int = 5) -> list[dict]:
    matches = []
    for item in candidates:
        if item.get("id") == target.get("id") or item.get("is_deleted") or item.get("duplicate_of"):
            continue
        score = similarity_score(target.get("title", ""), target.get("description", ""), item.get("title", ""), item.get("description", ""))
        if score >= threshold:
            matches.append({"id": item["id"], "report_code": item.get("report_code") or f"BUG-{int(item['id']):06d}",
                            "title": item.get("title", ""), "status": item.get("status", ""),
                            "severity": item.get("severity", ""), "message_url": item.get("message_url", ""),
                            "score": score})
    return sorted(matches, key=lambda row: (-row["score"], row["id"]))[:limit]
