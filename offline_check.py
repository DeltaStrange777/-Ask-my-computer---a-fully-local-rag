"""
Offline proof for the demo. Turn Wi-Fi off / unplug the cable, then run:

    python offline_check.py

It checks that there is no internet, that Ollama and the index work without it, and that a real
question gets a cited answer while an unanswerable one gets "not found".
"""
import socket
import sys

import local_rag as rag


def online():
    for host in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            socket.create_connection(host, timeout=2).close()
            return True
        except OSError:
            continue
    return False


def line(ok, text):
    print(("PASS  " if ok else "FAIL  ") + text)
    return ok


def main():
    results = []
    is_online = online()
    print("Internet reachable: " + ("YES - turn Wi-Fi off first for a valid demo" if is_online else "no (good)"))
    results.append(line(not is_online, "No internet connection"))

    try:
        rag.embed_text("test")
        results.append(line(True, f"Ollama embeddings work ({rag.EMBED_MODEL})"))
    except Exception as e:
        results.append(line(False, f"Ollama not reachable: {e}"))
        sys.exit(1)

    rag.build_index(log=lambda *_: None)
    n = rag.get_collection().count()
    results.append(line(n > 0, f"Index loaded from disk: {n} chunks, {len(rag.list_documents())} files"))

    model = rag.DEFAULT_CHAT_MODEL
    q1 = input("Question about your documents (Enter = 'What is leverage?'): ").strip() or "What is leverage?"
    ans, srcs = rag.ask_rag(q1, model)
    print(f"\n{ans}\n")
    for i, s in enumerate(srcs, 1):
        print(f"  [{i}] {s['source']} | {s['location']}\n      {s['path']}")
    results.append(line(bool(srcs) and bool(ans), "Answer produced with file + page citations"))

    ans2, _ = rag.ask_rag("Who won the 2018 FIFA World Cup?", model)
    print(f"\nUnanswerable test -> {ans2}")
    results.append(line("find this information" in ans2.lower().replace("’", "'"), "Unanswerable question gives 'not found'"))

    print("\nOVERALL: " + ("ALL PASS" if all(results) else "SOMETHING FAILED"))


if __name__ == "__main__":
    main()
