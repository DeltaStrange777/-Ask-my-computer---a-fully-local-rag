"""
Generate a small test set from your own indexed documents.

    python make_testset.py                    # 8 questions, written by DEFAULT_CHAT_MODEL
    python make_testset.py --n 10 --model qwen3:8b

Output: testset.json  (open it, delete bad questions, add your own).
Each answerable question remembers which file it came from (expected_source).
A few "unanswerable" questions are added to test the "not found" behaviour.
"""
import argparse
import json
import random
import re
from collections import defaultdict

import local_rag as rag
from ollama import chat

UNANSWERABLE = [
    "Who won the 2018 FIFA World Cup?",
    "What is the recipe for chocolate cake?",
    "What is the boiling point of mercury?",
]


def alpha_ratio(text):
    letters = sum(c.isalpha() for c in text)
    return letters / max(len(text), 1)


def make_question(model, passage):
    prompt = f"""Read the passage below and write ONE specific question that can be answered
using only this passage.

Rules:
- Do not mention "the passage", "the text" or "the document".
- The question must make sense on its own (name the subject, not "it" or "this").
- Output only the question, nothing else.

Passage:
{passage}
"""
    try:
        resp = chat(model=model, messages=[{"role": "user", "content": prompt}], think=False)
    except TypeError:  # older ollama client without the think argument
        resp = chat(model=model, messages=[{"role": "user", "content": prompt}])
    q = resp.message.content or ""
    q = re.sub(r"<think>.*?</think>", "", q, flags=re.DOTALL).strip()
    q = q.splitlines()[-1].strip() if q else ""
    return q.strip('"“” ')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8, help="number of answerable questions")
    ap.add_argument("--model", default=rag.DEFAULT_CHAT_MODEL, help="model that writes the questions")
    ap.add_argument("--out", default="testset.json")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    col = rag.get_collection()
    if col.count() == 0:
        raise SystemExit("Index is empty. Run the app or `python local_rag.py` first to build it.")

    data = col.get(include=["documents", "metadatas"])

    # group usable chunks by file; prefer text-like chunks over number tables
    by_file = defaultdict(list)
    for doc, meta in zip(data["documents"], data["metadatas"]):
        if len(doc) >= 300 and alpha_ratio(doc) >= 0.5:
            by_file[meta["source"]].append((doc, meta))
    if not by_file:  # fall back to anything long enough
        for doc, meta in zip(data["documents"], data["metadatas"]):
            if len(doc) >= 200:
                by_file[meta["source"]].append((doc, meta))
    for chunks in by_file.values():
        random.shuffle(chunks)

    # round-robin across files so every document gets covered
    picked = []
    files = list(by_file)
    random.shuffle(files)
    while len(picked) < args.n and any(by_file[f] for f in files):
        for f in files:
            if by_file[f] and len(picked) < args.n:
                picked.append(by_file[f].pop())

    items = []
    for doc, meta in picked:
        q = make_question(args.model, doc)
        if not q.endswith("?") or len(q) < 15:
            print(f"Skipped a bad question from {meta['source']}: {q!r}")
            continue
        page = meta.get("page", -1)
        items.append({
            "type": "answerable",
            "question": q,
            "expected_source": meta["source"],
            "expected_page": page if page and page > 0 else None,
            "source_chunk": doc[:400],
        })
        print(f"[{meta['source']}] {q}")

    for q in UNANSWERABLE:
        items.append({"type": "unanswerable", "question": q, "expected_source": None})

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    print(f"\nSaved {len(items)} questions to {args.out}. Open it and delete or fix any bad ones.")


if __name__ == "__main__":
    main()