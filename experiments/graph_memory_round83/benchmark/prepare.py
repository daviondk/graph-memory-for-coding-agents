"""Project texts and complete archived rankings into anonymous matching features."""
from collections import Counter, defaultdict
from functools import lru_cache
from fractions import Fraction
import math
import re

from common import arguments, digest, load_source, store

WORD = re.compile(r"[^\W_]+(?:[-'\u2019][^\W_]+)*")
ALIAS = {"BM25": "bm25_official", "Contriever": "contriever_session", "Flat": "flat_fusion",
         "Position": "position_control", "Exhaustive": "exhaustive_rerank"}


@lru_cache(maxsize=60000)
def tokenize(text):
    words, qualified = set(), set()
    for m in WORD.finditer(text):
        surface = m.group()
        word = surface.casefold()
        if len(word) < 3 and not word.isdigit():
            continue
        words.add(word)
        if surface[0].isupper() or "-" in surface or any(c.isdigit() for c in surface):
            qualified.add(word)
    return frozenset(words), frozenset(qualified)


def features(question, texts, opened):
    documents, df, qualified = {}, Counter(), set()
    for doc, turns in texts.items():
        doc_words, document = set(), []
        for turn in turns:
            words, caps = tokenize(turn)
            doc_words.update(words)
            qualified.update(caps)
            document.append(words)
        df.update(doc_words)
        documents[doc] = document
    n = len(documents)
    query_words = tokenize(question)[0]
    qterms = sorted(t for t in query_words if 0 < df[t] <= n / 2)
    qindex = {t: i for i, t in enumerate(qterms)}
    eligible = {t for t in qualified - query_words if 2 <= df[t] <= 5}
    groups = defaultdict(list)
    for t in eligible:
        groups[df[t]].append(t)
    perm = {}
    for terms in groups.values():
        terms.sort(key=lambda t: digest("830719|" + t))
        perm.update(zip(terms, terms[1:] + terms[:1]))
    # No other rare term can be emitted by a real or rotated anchor.
    anchor = set().union(*(words for d in opened[:4] for words in documents[d])) & eligible
    vocab = sorted(anchor | {perm[t] for t in anchor})
    ri = {t: i for i, t in enumerate(vocab)}
    def weight(t):
        return round(1000 * (1 + math.log((n + 1) / (df[t] + 1))))
    docs = {}
    for d in opened[:10]:
        docs[str(d)] = [[sorted(qindex[t] for t in words & qindex.keys()),
                         sorted(ri[t] for t in words & ri.keys())] for words in documents[d]]
    return {"q": [weight(t) for t in qterms], "r": [weight(t) for t in vocab],
            "p": [ri[perm[t]] if t in anchor else -1 for t in vocab], "d": docs,
            "unique_sessions": n, "indexed_user_turns": sum(map(len, documents.values())),
            "eligible_terms": len(eligible)}


def project(data, archive):
    references = load_source(archive / "dretr/ranks.jsonl", "dretr/ranks.jsonl")
    stella = load_source(archive / "dretr/stella_ranks.jsonl", "dretr/stella_ranks.jsonl")
    papr = load_source(archive / "comparators/papr_ranks.jsonl", "comparators/papr_ranks.jsonl")
    papr = {r["question_id"]: r for r in papr if "question_id" in r}
    assert len(data) == len(references) == len(stella) == len(papr) == 500
    bank = []
    for i, (src, refs, st) in enumerate(zip(data, references, stella)):
        question = src["question"]
        qsha = digest(question)
        assert refs["row"] == st["row"] == i and qsha == refs["query_sha256"] == st["query_sha256"]
        ids = src["haystack_session_ids"]
        canon = {}
        for j, sid in enumerate(ids):
            canon.setdefault(sid, j)
        def unique(order):
            return list(dict.fromkeys(canon[ids[j]] for j in order))
        orders = {name: refs["ranks"][key] for name, key in ALIAS.items()}
        orders["Stella"] = st["ranks"]
        assert all(sorted(order) == list(range(len(ids))) for order in orders.values())
        # Use exact three-term rational comparison for ties across rank permutations.
        ranks = [{j: pos for pos, j in enumerate(orders[name], 1)}
                 for name in ("Position", "Exhaustive", "Stella")]
        reciprocal = {pos: Fraction(1, 10 + pos) for pos in range(1, len(ids) + 1)}
        opened = unique(sorted(range(len(ids)), key=lambda j: (-sum(reciprocal[r[j]] for r in ranks), j)))
        published = papr[src["question_id"]]
        raw_papr = [canon[sid] for sid in published["top20_session_ids"]]
        assert published["top5_session_ids"] == published["top20_session_ids"][:5]
        archived = {name: unique(order)[:5] for name, order in orders.items()}
        archived["Papr"] = list(dict.fromkeys(raw_papr))[:5]
        archived["PaprRaw"] = raw_papr[:5]
        assert len(opened) >= 10 and all(len(v) == 5 for v in archived.values())
        texts = {j: [t["content"] for t in src["haystack_sessions"][j] if t["role"] == "user"]
                 for j in canon.values()}
        bank.append({"row": i, "query_sha256": qsha, "open": opened[:10], "base": archived,
                     **features(question, texts, opened)})
    return bank


if __name__ == "__main__":
    args = arguments(sources=True)
    records = project(load_source(args.data, "longmemeval_s_cleaned.json"), args.archive)
    store("blind.json.gz", records, args.verify)
    print("Source checksums and blind projection:", len(records), "questions")

