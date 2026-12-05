"""Fuse bounded semantic and keyword candidates within the caller's scope."""

import re


def rerank_memory(store, query, scope):
    semantic = store.max_marginal_relevance_search(
        query, k=4, fetch_k=10, lambda_mult=0.5, filter=scope,
    )
    exact = re.findall(r"\b[A-Z]{2,8}-[A-Z]{2,8}\b|\bETF\s+(?:net\s+)?(?:outflows|inflows)\b", query, re.I)
    keywords = re.findall(r"\b[a-zA-Z]{4,}\b", query)
    terms = list(dict.fromkeys(exact + keywords))[:6]
    forms = list(dict.fromkeys(form for term in terms for form in (term, term.lower(), term.upper(), term.title())))
    lexical = []
    if forms:
        results = store.get(
            where=scope,
            where_document={"$or": [{"$contains": form} for form in forms]},
            include=["documents"],
            limit=24,
        )
        if isinstance(results, dict):
            lexical = [text for text in results.get("documents") or [] if text]

    # Rank lexical hits by whole phrases and words before combining both ranked lists.
    phrases = [re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.I) for term in exact]
    words = [re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.I) for term in terms]
    lexical = sorted(
        dict.fromkeys(lexical),
        key=lambda text: (
            sum(bool(pattern.search(text)) for pattern in phrases),
            sum(bool(pattern.search(text)) for pattern in words),
        ),
        reverse=True,
    )
    scores = {}
    for ranked in ([doc.page_content for doc in semantic], lexical):
        for position, text in enumerate(dict.fromkeys(ranked), start=1):
            scores[text] = scores.get(text, 0) + 1 / (10 + position)
    return sorted(scores, key=scores.get, reverse=True)[:4]
