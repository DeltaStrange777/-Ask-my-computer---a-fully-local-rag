"""
Score the local RAG engine on testset.json, for one or more chat models.

    python add_answers.py                               # once, adds expected answers
    python run_eval.py                                  # all models; Qwen3 run with thinking off AND on
    python run_eval.py --models qwen3:4b gemma3:4b
    python run_eval.py --thinking off                   # or: on / both
    python run_eval.py --top-k 8                        # compare retrieval settings

Columns
  Retrieval hit   expected file appears in the cited sources
  Correct         a judge model (JUDGE_MODEL) says the answer matches expected_answer
  False not-found right file retrieved but the model answered "not found"
  Not-found OK    unanswerable question correctly answered "not found"
  Avg sec         seconds per question (retrieval + generation, judging not included)

Answers and verdicts are saved to eval_results.json - spot-check some of the judge's verdicts.
"""
import argparse
import json
import re
import time

from ollama import chat

import local_rag as rag

JUDGE_MODEL = "qwen3:8b"
THINKING_PREFIXES = getattr(rag, "THINKING_PREFIXES", ("qwen3",))


def llm(model, prompt):
    msgs = [{"role": "user", "content": prompt}]
    try:
        resp = chat(model=model, messages=msgs, think=False)
    except TypeError:
        resp = chat(model=model, messages=msgs)
    return re.sub(r"<think>.*?</think>", "", resp.message.content or "", flags=re.DOTALL).strip()


def said_not_found(answer):
    a = answer.lower().replace("’", "'")
    return "find this information" in a or "couldn't find" in a


def judge(question, expected, answer):
    prompt = f"""You are grading an answer against a reference answer.

Question: {question}
Reference answer: {expected}
Answer to grade: {answer}

Is the answer to grade correct, meaning it contains the key facts of the reference answer and
does not contradict it? Extra detail is fine. Reply with exactly one word: CORRECT or INCORRECT."""
    verdict = llm(JUDGE_MODEL, prompt).upper()
    if "INCORRECT" in verdict:
        return False
    if "CORRECT" in verdict:
        return True
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testset", default="testset.json")
    ap.add_argument("--models", nargs="*", default=list(rag.AVAILABLE_MODELS.values()))
    ap.add_argument("--top-k", type=int, default=rag.TOP_K)
    ap.add_argument("--thinking", choices=["off", "on", "both"], default="both",
                    help="thinking mode for Qwen3 models (other models are run once)")
    ap.add_argument("--out", default="eval_results.json")
    args = ap.parse_args()

    with open(args.testset, encoding="utf-8") as f:
        items = json.load(f)
    n_ans = sum(1 for i in items if i["type"] == "answerable")
    n_un = sum(1 for i in items if i["type"] == "unanswerable")

    runs = []  # (model, think flag, label)
    for m in args.models:
        if m.startswith(THINKING_PREFIXES):
            if args.thinking in ("off", "both"):
                runs.append((m, False, "off"))
            if args.thinking in ("on", "both"):
                runs.append((m, True, "on"))
        else:
            runs.append((m, False, "-"))

    # ---- pass 1: generate answers (one model at a time, so models are not reloaded)
    all_results = {}
    for model, think, label in runs:
        key = f"{model} [think {label}]" if label != "-" else model
        print(f"\n=== {key} ===")
        try:
            rag.ask_rag("warm up", model, top_k=1, think=think)  # load model; time not counted
        except Exception as e:
            print(f"  Could not run {model}: {e}")
            continue
        results = []
        for item in items:
            t0 = time.time()
            try:
                answer, sources = rag.ask_rag(item["question"], model, args.top_k, think=think)
            except Exception as e:
                answer, sources = f"ERROR: {e}", []
            secs = time.time() - t0
            cited = [s["source"] for s in sources]
            results.append({
                "question": item["question"],
                "type": item["type"],
                "expected_source": item["expected_source"],
                "expected_answer": item.get("expected_answer"),
                "retrieval_hit": (item["expected_source"] in cited) if item["expected_source"] else None,
                "said_not_found": said_not_found(answer),
                "correct": None,
                "seconds": round(secs, 1),
                "answer": answer,
                "cited": cited,
            })
            print(f"  {secs:5.1f}s  {item['question'][:70]}")
        all_results[key] = (model, label, results)

    # ---- pass 2: judge correctness (judge model loaded once)
    print(f"\nJudging answers with {JUDGE_MODEL}...")
    for key, (_m, _l, results) in all_results.items():
        for r in results:
            if r["type"] == "answerable" and r["expected_answer"] and not r["answer"].startswith("ERROR"):
                r["correct"] = judge(r["question"], r["expected_answer"], r["answer"])

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({k: v[2] for k, v in all_results.items()}, f, indent=2, ensure_ascii=False)

    # ---- table
    print(f"\nResults (top-k = {args.top_k}, {n_ans} answerable + {n_un} unanswerable)\n")
    print(f"{'Model':<16}{'Think':<7}{'Retr. hit':<11}{'Correct':<10}{'False NF':<10}{'NF OK':<8}{'Avg sec':<8}")
    unjudged = 0
    for key, (model, label, results) in all_results.items():
        a = [r for r in results if r["type"] == "answerable"]
        u = [r for r in results if r["type"] == "unanswerable"]
        hits = sum(1 for r in a if r["retrieval_hit"])
        judged = [r for r in a if r["correct"] is not None]
        unjudged += len(a) - len(judged)
        correct = sum(1 for r in judged if r["correct"])
        fnf = sum(1 for r in a if r["retrieval_hit"] and r["said_not_found"])
        nfok = sum(1 for r in u if r["said_not_found"])
        avg = round(sum(r["seconds"] for r in results) / max(len(results), 1), 1)
        print(f"{model:<16}{label:<7}{hits}/{len(a):<9}{correct}/{len(judged):<8}{fnf}/{len(a):<8}{nfok}/{len(u):<6}{avg:<8}")
    if unjudged:
        print(f"\n{unjudged} answers were not judged (no expected_answer). Run add_answers.py or fill them in.")
    print(f"\nAll answers and verdicts saved to {args.out}.")


if __name__ == "__main__":
    main()