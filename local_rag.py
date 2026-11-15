# """
# "Ask my computer" -> a fully local document assistant.
# Ollama (chat + embeddings) + ChromaDB (vector store) + Docling (extraction).
# Everything is configured in config.json (folders, models, top_k). Nothing leaves your machine.

# Import-safe: importing this file defines functions only. Nothing runs until you
# call them (assistant_app.py) or run this file directly (terminal chat).

#     python local_rag.py             # terminal chat
#     python local_rag.py --rebuild   # wipe the index and re-index everything
# """
# import hashlib
# import json
# import os
# import re
# import sys

# BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# # ------------------------------------------------------------------ config (config.json)
# def _load_config():
#     cfg = {
#         "folders": ["test_documents"],        # folders to watch (absolute, or relative to this file)
#         "chat_model": "qwen3:4b",
#         "embed_model": "bge-m3:latest",       # multilingual (English + Arabic)
#         "models": ["qwen3:1.7b", "llama3.2:3b", "gemma3:4b", "qwen3:4b", "qwen3:8b"],
#         "top_k": 4,
#         "chunk_size": 1000,
#         "chunk_overlap": 150,
#         "offline_mode": True,                 # block any model download / telemetry attempt
#     }
#     path = os.path.join(BASE_DIR, "config.json")
#     if os.path.exists(path):
#         with open(path, encoding="utf-8") as f:
#             cfg.update(json.load(f))
#     return cfg


# CONFIG = _load_config()

# # Offline guards must be set BEFORE chromadb / docling are imported.
# os.environ["ANONYMIZED_TELEMETRY"] = "False"
# if CONFIG["offline_mode"]:
#     os.environ["HF_HUB_OFFLINE"] = "1"
#     os.environ["TRANSFORMERS_OFFLINE"] = "1"

# import chromadb  # noqa: E402
# from docling.document_converter import DocumentConverter  # noqa: E402
# from ollama import chat, embeddings  # noqa: E402

# from xlsx_rows import xlsx_row_chunks  # noqa: E402

# DB_PATH = os.path.join(BASE_DIR, "chroma_db")   # index lives next to this file
# def _absolute_folder(folder):
#     return os.path.normcase(os.path.abspath(folder if os.path.isabs(folder) else os.path.join(BASE_DIR, folder)))


# def _configured_folders():
#     return [_absolute_folder(f) for f in CONFIG.get("folders", ["test_documents"])]


# FOLDERS = _configured_folders()
# DOCS_FOLDER = FOLDERS[0] if FOLDERS else BASE_DIR
# COLLECTION_NAME = "documents"  # legacy collection is retained for the original folder

# EMBED_MODEL = CONFIG["embed_model"]
# DEFAULT_CHAT_MODEL = CONFIG["chat_model"]
# AVAILABLE_MODELS = {str(i): m for i, m in enumerate(CONFIG["models"], start=1)}

# SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".xlsx", ".pptx")
# CHUNK_SIZE = CONFIG["chunk_size"]
# CHUNK_OVERLAP = CONFIG["chunk_overlap"]
# TOP_K = CONFIG["top_k"]
# THINKING_PREFIXES = ("qwen3",)  # models that support the `think` option

# LOCATION_WORD = {".pdf": "page", ".docx": "page", ".pptx": "slide", ".xlsx": "sheet"}
# NOT_FOUND = "I couldn't find this information in the provided documents."

# _client = None
# _collection = None
# _collections = {}
# _converter = None


# # ------------------------------------------------------------------ helpers
# def _save_config():
#     """Atomically persist folder settings without disturbing model/RAG settings."""
#     path = os.path.join(BASE_DIR, "config.json")
#     tmp = path + ".tmp"
#     with open(tmp, "w", encoding="utf-8") as f:
#         json.dump(CONFIG, f, indent=2, ensure_ascii=False)
#         f.write("\n")
#     os.replace(tmp, path)


# def _collection_name(folder):
#     """Stable per-folder collection name; migrate the original folder to legacy `documents`."""
#     folder = _absolute_folder(folder)
#     mapping = CONFIG.setdefault("folder_collections", {})
#     if folder not in mapping:
#         if not mapping and folder in FOLDERS:
#             mapping[folder] = COLLECTION_NAME
#         else:
#             mapping[folder] = "folder_" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:24]
#         _save_config()
#     return mapping[folder]


# def get_collection(folder=None):
#     """Open the persistent collection for one folder. No folder keeps legacy CLI behavior."""
#     global _client, _collection
#     if _client is None:
#         _client = chromadb.PersistentClient(path=DB_PATH)
#     if folder is None:
#         folder = FOLDERS[0] if FOLDERS else DOCS_FOLDER
#     name = _collection_name(folder)
#     if name not in _collections:
#         _collections[name] = _client.get_or_create_collection(
#             name=name, metadata={"hnsw:space": "cosine"})
#     if name == COLLECTION_NAME:
#         _collection = _collections[name]
#     return _collections[name]


# def reset_collection(folder=None):
#     """Delete and recreate only the selected folder's index."""
#     global _collection
#     collection = get_collection(folder)
#     name = collection.name
#     try:
#         _client.delete_collection(name)
#     except Exception:
#         pass
#     _collections.pop(name, None)
#     if name == COLLECTION_NAME:
#         _collection = None
#     return get_collection(folder)


# def add_folder(folder):
#     """Register a folder and persist it. Returns its normalized absolute path."""
#     folder = _absolute_folder(folder)
#     if not os.path.isdir(folder):
#         raise ValueError("That folder does not exist or cannot be accessed.")
#     if folder not in FOLDERS:
#         CONFIG.setdefault("folders", []).append(folder)
#         FOLDERS.append(folder)
#         _collection_name(folder)
#         _save_config()
#     return folder


# def remove_folder(folder):
#     """Remove a folder from the app and delete only its local index, never its files."""
#     global FOLDERS, DOCS_FOLDER, _collection
#     folder = _absolute_folder(folder)
#     if folder not in FOLDERS:
#         return 0
#     name = _collection_name(folder)
#     collection = get_collection(folder)
#     count = collection.count()
#     try:
#         _client.delete_collection(name)
#     except Exception:
#         pass
#     _collections.pop(name, None)
#     if name == COLLECTION_NAME:
#         _collection = None
#     FOLDERS = [f for f in FOLDERS if f != folder]
#     CONFIG["folders"] = [f for f in CONFIG.get("folders", []) if _absolute_folder(f) != folder]
#     CONFIG.get("folder_collections", {}).pop(folder, None)
#     if not FOLDERS:
#         # Keep the UI usable; the next folder added becomes active.
#         CONFIG["active_folder"] = ""
#     elif _absolute_folder(CONFIG.get("active_folder", FOLDERS[0])) == folder:
#         CONFIG["active_folder"] = FOLDERS[0]
#     DOCS_FOLDER = FOLDERS[0] if FOLDERS else BASE_DIR
#     _save_config()
#     return count


# def get_converter():
#     global _converter
#     if _converter is None:
#         _converter = DocumentConverter()
#     return _converter


# def embed_text(text):
#     return embeddings(model=EMBED_MODEL, prompt=text)["embedding"]


# def chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
#     """Split text into ~size-char chunks with overlap, preferring paragraph/line/sentence breaks."""
#     text = text.strip()
#     chunks = []
#     start = 0
#     while start < len(text):
#         end = min(start + size, len(text))
#         if end < len(text):
#             cut = max(
#                 text.rfind("\n\n", start, end),
#                 text.rfind("\n", start, end),
#                 text.rfind(". ", start, end),
#             )
#             if cut > start + size // 2:
#                 end = cut + 1
#         piece = text[start:end].strip()
#         if piece:
#             chunks.append(piece)
#         if end >= len(text):
#             break
#         start = max(end - overlap, start + 1)
#     return chunks


# def extract_pages(file_path):
#     """Return [(page_number_or_None, markdown_text), ...]. Tables come out as markdown."""
#     doc = get_converter().convert(file_path).document
#     pages = []
#     try:
#         for page_no in sorted(doc.pages.keys()):
#             md = doc.export_to_markdown(page_no=page_no)
#             if md.strip():
#                 pages.append((page_no, md))
#     except Exception:
#         pages = []
#     if not pages:  # DOCX etc. may carry no page info
#         md = doc.export_to_markdown()
#         if md.strip():
#             pages = [(None, md)]
#     return pages


# # ------------------------------------------------------------------ indexing
# def _as_list(folder):
#     if folder is None:
#         return FOLDERS
#     return [folder] if isinstance(folder, str) else list(folder)


# def _supported_files(folder):
#     for root, _dirs, files in os.walk(folder):
#         for file_name in sorted(files):
#             if file_name.startswith("~$") or not file_name.lower().endswith(SUPPORTED_EXTENSIONS):
#                 continue
#             yield os.path.join(root, file_name)


# def folder_signature(folders=None):
#     """Cheap fingerprint (path + modified time + size of every supported file).
#     If it changes, a file was added, edited or deleted. Costs one directory walk, no reading."""
#     h = hashlib.md5()
#     for folder in _as_list(folders):
#         if not os.path.isdir(folder):
#             continue
#         for p in _supported_files(folder):
#             try:
#                 st = os.stat(p)
#             except OSError:
#                 continue
#             h.update(f"{p}|{st.st_mtime}|{st.st_size}\n".encode("utf-8", "ignore"))
#     return h.hexdigest()


# def index_file(collection, file_path, source):
#     """Index one file. Returns 'skipped', 'indexed' or 'empty'. Re-indexes if the file changed."""
#     mtime = os.path.getmtime(file_path)

#     existing = collection.get(where={"path": file_path}, include=["metadatas"], limit=1)
#     if existing["ids"]:
#         if existing["metadatas"][0].get("mtime") == mtime:
#             return "skipped"
#         collection.delete(where={"path": file_path})  # changed -> drop old chunks

#     ext = os.path.splitext(file_path)[1].lower()
#     ids, docs, metas, vecs = [], [], [], []
#     n = 0
#     if ext == ".xlsx":
#         pieces = xlsx_row_chunks(file_path)  # one chunk per row, every value labelled with its header
#     else:
#         pieces = [(p, c) for p, text in extract_pages(file_path) for c in chunk_text(text)]
#     for page_no, chunk in pieces:
#         ids.append(f"{file_path}::{n}")
#         docs.append(chunk)
#         vecs.append(embed_text(chunk))
#         metas.append({
#             "source": source,
#             "path": file_path,
#             "file_type": ext.lstrip(".").upper(),
#             "chunk_id": n,
#             "page": page_no if page_no is not None else -1,  # -1 = unknown
#             "mtime": mtime,
#         })
#         n += 1

#     if not ids:
#         return "empty"
#     collection.add(ids=ids, embeddings=vecs, documents=docs, metadatas=metas)
#     return "indexed"


# def build_index(rebuild=False, folder=None, log=print):
#     """Sync one selected folder (or all configured folders when called without one)."""
#     folders = _as_list(folder)
#     summary = {"indexed": 0, "skipped": 0, "empty": 0, "failed": 0, "removed": 0}
#     for fld in folders:
#         collection = reset_collection(fld) if rebuild else get_collection(fld)
#         roots, seen = [], set()
#         if not os.path.isdir(fld):
#             log(f"Folder not found (skipped): {fld}")
#             continue
#         roots.append(os.path.join(os.path.abspath(fld), ""))
#         for file_path in _supported_files(fld):
#             seen.add(file_path)
#             source = os.path.relpath(file_path, fld)
#             try:
#                 status = index_file(collection, file_path, source)
#                 if status == "indexed":
#                     log(f"Indexed {source}")
#                 summary[status] += 1
#             except Exception as e:
#                 log(f"ERROR processing {source}: {e}")
#                 summary["failed"] += 1
#         stored = {m["path"] for m in collection.get(include=["metadatas"])["metadatas"] if m and "path" in m}
#         for gone in stored - seen:
#             if any(os.path.abspath(gone).startswith(r) for r in roots):
#                 collection.delete(where={"path": gone})
#                 summary["removed"] += 1
#                 log(f"Removed from index (file deleted): {gone}")
#         log(f"Index ready. Chunks in database: {collection.count()}")
#     return summary


# def forget_folder(folder):
#     """Remove indexed content from a folder; files on disk are untouched."""
#     collection = get_collection(folder)
#     paths = {m["path"] for m in collection.get(include=["metadatas"])["metadatas"] if m and "path" in m}
#     for path in paths:
#         collection.delete(where={"path": path})
#     return len(paths)


# def list_documents(folder=None):
#     data = get_collection(folder).get(include=["metadatas"])
#     return sorted({m["source"] for m in data["metadatas"] if m and "source" in m})


# # ------------------------------------------------------------------ question answering
# _SKIP_WORDS = {"What", "Which", "Who", "Whom", "Whose", "When", "Where", "Why", "How", "Is", "Are", "Was",
#                "Were", "Do", "Does", "Did", "Can", "Could", "Should", "Would", "Will", "The", "A", "An",
#                "In", "On", "Of", "I", "Tell", "Give", "Show", "List", "Explain", "Describe"}


# def find_names(query, limit=3):
#     """Capitalised names in the question ('Kuwait', 'Saudi Arabia'); question words are ignored."""
#     text = re.sub(r"['’]s\b", "", query)
#     names = []
#     for m in re.finditer(r"[A-Z][\w-]*(?:\s+[A-Z][\w-]*)*", text):
#         words = m.group(0).split()
#         while words and words[0] in _SKIP_WORDS:
#             words.pop(0)
#         name = " ".join(words)
#         if len(name) >= 3 and name not in names:
#             names.append(name)
#     return names[:limit]


# def retrieve(collection, query_vec, query, top_k):
#     """Vector search plus a keyword boost: for every name in the question, the best chunks that
#     contain that exact name are added first, so an exact name (Kuwait, Egypt) is never missed.
#     Returns [(chunk, metadata, distance), ...] with at most top_k items."""
#     inc = ["documents", "metadatas", "distances"]
#     per_name = []
#     for name in find_names(query):
#         try:
#             r = collection.query(query_embeddings=[query_vec], n_results=2,
#                                  where_document={"$contains": name}, include=inc)
#         except Exception:
#             continue
#         per_name.append([(cid, r["documents"][0][i], r["metadatas"][0][i], r["distances"][0][i])
#                          for i, cid in enumerate(r["ids"][0])])

#     hits, seen = [], set()

#     def add(cid, doc, meta, dist):
#         if cid not in seen and len(hits) < top_k:
#             seen.add(cid)
#             hits.append((doc, meta, dist))

#     for rank in range(2):  # best chunk of every name first, then the second best
#         for lst in per_name:
#             if rank < len(lst):
#                 add(*lst[rank])

#     r = collection.query(query_embeddings=[query_vec], n_results=top_k, include=inc)
#     for i, cid in enumerate(r["ids"][0]):
#         add(cid, r["documents"][0][i], r["metadatas"][0][i], r["distances"][0][i])
#     return hits


# def _location(meta, chunk):
#     """Human-readable place in the file: 'page 3', 'slide 5', 'sheet 1 (Data)'."""
#     ext = "." + meta["file_type"].lower()
#     word = LOCATION_WORD.get(ext, "page")
#     page = meta.get("page", -1)
#     if not page or page < 1:
#         return "whole document (no page info)"
#     if ext == ".xlsx":
#         m = re.match(r"Sheet (.+?): ", chunk)
#         return f"sheet {page} ({m.group(1)})" if m else f"sheet {page}"
#     return f"{word} {page}"


# def ask_rag(query, chat_model=DEFAULT_CHAT_MODEL, top_k=TOP_K, think=False, folder=None):
#     """Return (answer, sources). Each source: source, path, file_type, chunk_id, location, distance, text."""
#     collection = get_collection(folder)
#     if collection.count() == 0:
#         return "The index is empty. Add documents to the folder and build the index first.", []

#     hits = retrieve(collection, embed_text(query), query, top_k)

#     sources = []
#     blocks = []
#     for i, (chunk, meta, dist) in enumerate(hits, start=1):
#         location = _location(meta, chunk)
#         blocks.append(f"[{i}] {meta['source']} ({location})\n{chunk}")
#         sources.append({
#             "source": meta["source"],
#             "path": meta["path"],
#             "file_type": meta["file_type"],
#             "chunk_id": meta["chunk_id"],
#             "location": location,
#             "distance": round(dist, 3),
#             "text": chunk,
#         })
#     context = "\n\n".join(blocks)

#     prompt = f"""You are a helpful assistant answering questions about the user's own documents.

# Answer the question using ONLY the context below. Do not use outside knowledge and do not add notes from it.
# Quote numbers exactly as they appear in the context. Never estimate or guess a number.
# Cite the context block(s) you used with their numbers, like [1] or [2].
# If the answer is not contained in the context, say exactly:
# "{NOT_FOUND}"

# Context:
# {context}

# Question:
# {query}
# """

#     is_qwen = chat_model.startswith(THINKING_PREFIXES)
#     if is_qwen and not think:
#         prompt += "\n/no_think"  # fallback: some Ollama versions ignore think=False
#     messages = [{"role": "user", "content": prompt}]
#     extra = {"think": think} if chat_model.startswith(THINKING_PREFIXES) else {}
#     try:
#         response = chat(model=chat_model, messages=messages, **extra)
#     except TypeError:  # older ollama client without the `think` argument
#         response = chat(model=chat_model, messages=messages)
#     answer = response.message.content or ""
#     answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)  # qwen3 reasoning
#     answer = re.sub(r"^.*</think>", "", answer, flags=re.DOTALL).strip()  # reasoning with no opening tag
#     return answer, sources


# # ------------------------------------------------------------------ terminal chat
# def main():
#     print("\nAvailable Models:")
#     for key, name in AVAILABLE_MODELS.items():
#         print(f"{key}. {name}")
#     choice = input("Select model: ").strip()
#     chat_model = AVAILABLE_MODELS.get(choice, DEFAULT_CHAT_MODEL)
#     print(f"Using model: {chat_model}\n")

#     build_index(rebuild="--rebuild" in sys.argv)
#     last_sig = folder_signature()

#     while True:
#         query = input("\nMessage assistant (type exit to quit) ").strip()
#         if not query:
#             continue
#         if query.lower() == "exit":
#             break

#         sig = folder_signature()  # pick up added / edited / deleted files without restarting
#         if sig != last_sig:
#             build_index()
#             last_sig = sig

#         if query.lower() in ("list documents", "what documents are loaded?",
#                              "what documents do you know about?", "show documents",
#                              "loaded documents"):
#             docs = list_documents()
#             print(f"\nDocuments loaded: {len(docs)}\n")
#             for d in docs:
#                 print(f"- {d}")
#             continue

#         answer, sources = ask_rag(query, chat_model)
#         print("\n===== ANSWER =====\n")
#         print(answer)
#         print("\n===== SOURCES =====\n")
#         for i, s in enumerate(sources, start=1):
#             print(f"[{i}] {s['source']} | {s['location']} | chunk {s['chunk_id']} | distance {s['distance']}")
#             print(f"    {s['path']}")

#     print("Exited chat loop")


# if __name__ == "__main__":
#     main()


"""
"Ask my computer" -> a fully local document assistant.
Ollama (chat + embeddings) + ChromaDB (vector store) + Docling (extraction).
Everything is configured in config.json (folders, models, top_k). Nothing leaves your machine.

Import-safe: importing this file defines functions only. Nothing runs until you
call them (assistant_app.py) or run this file directly (terminal chat).

    python local_rag.py             # terminal chat
    python local_rag.py --rebuild   # wipe the index and re-index everything
"""
import hashlib
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# ------------------------------------------------------------------ config (config.json)
def _load_config():
    cfg = {
        "folders": ["test_documents"],        # folders to watch (absolute, or relative to this file)
        "chat_model": "qwen3:4b",
        "embed_model": "bge-m3:latest",       # multilingual (English + Arabic)
        "models": ["qwen3:1.7b", "llama3.2:3b", "gemma3:4b", "qwen3:4b", "qwen3:8b"],
        "top_k": 4,
        "chunk_size": 1000,
        "chunk_overlap": 150,
        "offline_mode": True,                 # block any model download / telemetry attempt
    }
    path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


CONFIG = _load_config()

# Offline guards must be set BEFORE chromadb / docling are imported.
os.environ["ANONYMIZED_TELEMETRY"] = "False"
if CONFIG["offline_mode"]:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

import chromadb  # noqa: E402
from docling.document_converter import DocumentConverter  # noqa: E402
from ollama import chat, embeddings  # noqa: E402

from xlsx_rows import xlsx_row_chunks  # noqa: E402

DB_PATH = os.path.join(BASE_DIR, "chroma_db")   # index lives next to this file
def _absolute_folder(folder):
    return os.path.normcase(os.path.abspath(folder if os.path.isabs(folder) else os.path.join(BASE_DIR, folder)))


def _configured_folders():
    return [_absolute_folder(f) for f in CONFIG.get("folders", ["test_documents"])]


FOLDERS = _configured_folders()
DOCS_FOLDER = FOLDERS[0] if FOLDERS else BASE_DIR
COLLECTION_NAME = "documents"  # legacy collection is retained for the original folder

EMBED_MODEL = CONFIG["embed_model"]
DEFAULT_CHAT_MODEL = CONFIG["chat_model"]
AVAILABLE_MODELS = {str(i): m for i, m in enumerate(CONFIG["models"], start=1)}

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".xlsx", ".pptx")
CHUNK_SIZE = CONFIG["chunk_size"]
CHUNK_OVERLAP = CONFIG["chunk_overlap"]
TOP_K = CONFIG["top_k"]
THINKING_PREFIXES = ("qwen3",)  # models that support the `think` option

LOCATION_WORD = {".pdf": "page", ".docx": "page", ".pptx": "slide", ".xlsx": "sheet"}
NOT_FOUND = "I couldn't find this information in the provided documents."

_client = None
_collection = None
_collections = {}
_converter = None


# ------------------------------------------------------------------ helpers
def _save_config():
    """Atomically persist folder settings without disturbing model/RAG settings."""
    path = os.path.join(BASE_DIR, "config.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(CONFIG, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def _collection_name(folder):
    """Stable per-folder collection name; migrate the original folder to legacy `documents`."""
    folder = _absolute_folder(folder)
    mapping = CONFIG.setdefault("folder_collections", {})
    if folder not in mapping:
        if not mapping and folder in FOLDERS:
            mapping[folder] = COLLECTION_NAME
        else:
            mapping[folder] = "folder_" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:24]
        _save_config()
    return mapping[folder]


def get_collection(folder=None):
    """Open the persistent collection for one folder. No folder keeps legacy CLI behavior."""
    global _client, _collection
    if _client is None:
        _client = chromadb.PersistentClient(path=DB_PATH)
    if folder is None:
        folder = FOLDERS[0] if FOLDERS else DOCS_FOLDER
    name = _collection_name(folder)
    if name not in _collections:
        _collections[name] = _client.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"})
    if name == COLLECTION_NAME:
        _collection = _collections[name]
    return _collections[name]


def reset_collection(folder=None):
    """Delete and recreate only the selected folder's index."""
    global _collection
    collection = get_collection(folder)
    name = collection.name
    try:
        _client.delete_collection(name)
    except Exception:
        pass
    _collections.pop(name, None)
    if name == COLLECTION_NAME:
        _collection = None
    return get_collection(folder)


def add_folder(folder):
    """Register a folder and persist it. Returns its normalized absolute path."""
    folder = _absolute_folder(folder)
    if not os.path.isdir(folder):
        raise ValueError("That folder does not exist or cannot be accessed.")
    if folder not in FOLDERS:
        CONFIG.setdefault("folders", []).append(folder)
        FOLDERS.append(folder)
        _collection_name(folder)
        _save_config()
    return folder


def remove_folder(folder):
    """Remove a folder from the app and delete only its local index, never its files."""
    global FOLDERS, DOCS_FOLDER, _collection
    folder = _absolute_folder(folder)
    if folder not in FOLDERS:
        return 0
    name = _collection_name(folder)
    collection = get_collection(folder)
    count = collection.count()
    try:
        _client.delete_collection(name)
    except Exception:
        pass
    _collections.pop(name, None)
    if name == COLLECTION_NAME:
        _collection = None
    FOLDERS = [f for f in FOLDERS if f != folder]
    CONFIG["folders"] = [f for f in CONFIG.get("folders", []) if _absolute_folder(f) != folder]
    CONFIG.get("folder_collections", {}).pop(folder, None)
    if not FOLDERS:
        # Keep the UI usable; the next folder added becomes active.
        CONFIG["active_folder"] = ""
    elif _absolute_folder(CONFIG.get("active_folder", FOLDERS[0])) == folder:
        CONFIG["active_folder"] = FOLDERS[0]
    DOCS_FOLDER = FOLDERS[0] if FOLDERS else BASE_DIR
    _save_config()
    return count


def get_converter():
    global _converter
    if _converter is None:
        _converter = DocumentConverter()
    return _converter


def embed_text(text):
    return embeddings(model=EMBED_MODEL, prompt=text)["embedding"]


def chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Split text into ~size-char chunks with overlap, preferring paragraph/line/sentence breaks."""
    text = text.strip()
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(
                text.rfind("\n\n", start, end),
                text.rfind("\n", start, end),
                text.rfind(". ", start, end),
            )
            if cut > start + size // 2:
                end = cut + 1
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def extract_pages(file_path):
    """Return [(page_number_or_None, markdown_text), ...]. Tables come out as markdown."""
    doc = get_converter().convert(file_path).document
    pages = []
    try:
        for page_no in sorted(doc.pages.keys()):
            md = doc.export_to_markdown(page_no=page_no)
            if md.strip():
                pages.append((page_no, md))
    except Exception:
        pages = []
    if not pages:  # DOCX etc. may carry no page info
        md = doc.export_to_markdown()
        if md.strip():
            pages = [(None, md)]
    return pages


# ------------------------------------------------------------------ indexing
def _as_list(folder):
    if folder is None:
        return FOLDERS
    return [folder] if isinstance(folder, str) else list(folder)


def _supported_files(folder):
    for root, _dirs, files in os.walk(folder):
        for file_name in sorted(files):
            if file_name.startswith("~$") or not file_name.lower().endswith(SUPPORTED_EXTENSIONS):
                continue
            yield os.path.join(root, file_name)


def folder_signature(folders=None):
    """Cheap fingerprint (path + modified time + size of every supported file).
    If it changes, a file was added, edited or deleted. Costs one directory walk, no reading."""
    h = hashlib.md5()
    for folder in _as_list(folders):
        if not os.path.isdir(folder):
            continue
        for p in _supported_files(folder):
            try:
                st = os.stat(p)
            except OSError:
                continue
            h.update(f"{p}|{st.st_mtime}|{st.st_size}\n".encode("utf-8", "ignore"))
    return h.hexdigest()


def index_file(collection, file_path, source):
    """Index one file. Returns 'skipped', 'indexed' or 'empty'. Re-indexes if the file changed."""
    mtime = os.path.getmtime(file_path)

    existing = collection.get(where={"path": file_path}, include=["metadatas"], limit=1)
    if existing["ids"]:
        if existing["metadatas"][0].get("mtime") == mtime:
            return "skipped"
        collection.delete(where={"path": file_path})  # changed -> drop old chunks

    ext = os.path.splitext(file_path)[1].lower()
    ids, docs, metas, vecs = [], [], [], []
    n = 0
    if ext == ".xlsx":
        pieces = xlsx_row_chunks(file_path)  # one chunk per row, every value labelled with its header
    else:
        pieces = [(p, c) for p, text in extract_pages(file_path) for c in chunk_text(text)]
    for page_no, chunk in pieces:
        ids.append(f"{file_path}::{n}")
        docs.append(chunk)
        vecs.append(embed_text(chunk))
        metas.append({
            "source": source,
            "path": file_path,
            "file_type": ext.lstrip(".").upper(),
            "chunk_id": n,
            "page": page_no if page_no is not None else -1,  # -1 = unknown
            "mtime": mtime,
        })
        n += 1

    if not ids:
        return "empty"
    collection.add(ids=ids, embeddings=vecs, documents=docs, metadatas=metas)
    return "indexed"


def build_index(rebuild=False, folder=None, log=print):
    """Sync one selected folder (or all configured folders when called without one)."""
    folders = _as_list(folder)
    summary = {"indexed": 0, "skipped": 0, "empty": 0, "failed": 0, "removed": 0}
    for fld in folders:
        collection = reset_collection(fld) if rebuild else get_collection(fld)
        roots, seen = [], set()
        if not os.path.isdir(fld):
            log(f"Folder not found (skipped): {fld}")
            continue
        roots.append(os.path.join(os.path.abspath(fld), ""))
        excluded = {
            os.path.normcase(os.path.abspath(p))
            for p in CONFIG.get("excluded_documents", {}).get(fld, [])
        }
        for file_path in _supported_files(fld):
            seen.add(file_path)
            if os.path.normcase(os.path.abspath(file_path)) in excluded:
                continue
            source = os.path.relpath(file_path, fld)
            try:
                status = index_file(collection, file_path, source)
                if status == "indexed":
                    log(f"Indexed {source}")
                summary[status] += 1
            except Exception as e:
                log(f"ERROR processing {source}: {e}")
                summary["failed"] += 1
        stored = {m["path"] for m in collection.get(include=["metadatas"])["metadatas"] if m and "path" in m}
        for gone in stored - seen:
            if any(os.path.abspath(gone).startswith(r) for r in roots):
                collection.delete(where={"path": gone})
                summary["removed"] += 1
                log(f"Removed from index (file deleted): {gone}")
        log(f"Index ready. Chunks in database: {collection.count()}")
    return summary


def forget_folder(folder):
    """Remove indexed content from a folder; files on disk are untouched."""
    collection = get_collection(folder)
    paths = {m["path"] for m in collection.get(include=["metadatas"])["metadatas"] if m and "path" in m}
    for path in paths:
        collection.delete(where={"path": path})
    return len(paths)


def list_documents(folder=None):
    data = get_collection(folder).get(include=["metadatas"])
    return sorted({m["source"] for m in data["metadatas"] if m and "source" in m})


def remove_document(folder, source):
    """Hide one document from this folder's app index; never touch the disk file.

    The exclusion is persisted so a normal app restart will not re-index it.
    Pressing Re-scan now clears exclusions and makes the file eligible again.
    """
    folder = _absolute_folder(folder)
    collection = get_collection(folder)
    data = collection.get(where={"source": source}, include=["metadatas"])
    paths = {
        os.path.normcase(os.path.abspath(m["path"]))
        for m in data["metadatas"] if m and m.get("path")
    }
    if not paths:
        # It may already be excluded or have no indexed chunks.
        candidate = os.path.normcase(os.path.abspath(os.path.join(folder, source)))
        if os.path.isfile(candidate):
            paths.add(candidate)
    for path in paths:
        collection.delete(where={"path": path})
    excluded = CONFIG.setdefault("excluded_documents", {}).setdefault(folder, [])
    excluded_set = {os.path.normcase(os.path.abspath(p)) for p in excluded}
    excluded_set.update(paths)
    CONFIG["excluded_documents"][folder] = sorted(excluded_set)
    _save_config()
    return len(paths)


def clear_excluded_documents(folder):
    """Allow previously hidden files in this folder to be indexed again."""
    folder = _absolute_folder(folder)
    excluded = CONFIG.setdefault("excluded_documents", {})
    if folder in excluded:
        excluded.pop(folder, None)
        _save_config()


# ------------------------------------------------------------------ question answering
_SKIP_WORDS = {"What", "Which", "Who", "Whom", "Whose", "When", "Where", "Why", "How", "Is", "Are", "Was",
               "Were", "Do", "Does", "Did", "Can", "Could", "Should", "Would", "Will", "The", "A", "An",
               "In", "On", "Of", "I", "Tell", "Give", "Show", "List", "Explain", "Describe"}


def find_names(query, limit=3):
    """Capitalised names in the question ('Kuwait', 'Saudi Arabia'); question words are ignored."""
    text = re.sub(r"['’]s\b", "", query)
    names = []
    for m in re.finditer(r"[A-Z][\w-]*(?:\s+[A-Z][\w-]*)*", text):
        words = m.group(0).split()
        while words and words[0] in _SKIP_WORDS:
            words.pop(0)
        name = " ".join(words)
        if len(name) >= 3 and name not in names:
            names.append(name)
    return names[:limit]


def retrieve(collection, query_vec, query, top_k):
    """Vector search plus a keyword boost: for every name in the question, the best chunks that
    contain that exact name are added first, so an exact name (Kuwait, Egypt) is never missed.
    Returns [(chunk, metadata, distance), ...] with at most top_k items."""
    inc = ["documents", "metadatas", "distances"]
    per_name = []
    for name in find_names(query):
        try:
            r = collection.query(query_embeddings=[query_vec], n_results=2,
                                 where_document={"$contains": name}, include=inc)
        except Exception:
            continue
        per_name.append([(cid, r["documents"][0][i], r["metadatas"][0][i], r["distances"][0][i])
                         for i, cid in enumerate(r["ids"][0])])

    hits, seen = [], set()

    def add(cid, doc, meta, dist):
        if cid not in seen and len(hits) < top_k:
            seen.add(cid)
            hits.append((doc, meta, dist))

    for rank in range(2):  # best chunk of every name first, then the second best
        for lst in per_name:
            if rank < len(lst):
                add(*lst[rank])

    r = collection.query(query_embeddings=[query_vec], n_results=top_k, include=inc)
    for i, cid in enumerate(r["ids"][0]):
        add(cid, r["documents"][0][i], r["metadatas"][0][i], r["distances"][0][i])
    return hits


def _location(meta, chunk):
    """Human-readable place in the file: 'page 3', 'slide 5', 'sheet 1 (Data)'."""
    ext = "." + meta["file_type"].lower()
    word = LOCATION_WORD.get(ext, "page")
    page = meta.get("page", -1)
    if not page or page < 1:
        return "whole document (no page info)"
    if ext == ".xlsx":
        m = re.match(r"Sheet (.+?): ", chunk)
        return f"sheet {page} ({m.group(1)})" if m else f"sheet {page}"
    return f"{word} {page}"


def ask_rag(query, chat_model=DEFAULT_CHAT_MODEL, top_k=TOP_K, think=False, folder=None):
    """Return (answer, sources). Each source: source, path, file_type, chunk_id, location, distance, text."""
    collection = get_collection(folder)
    if collection.count() == 0:
        return "The index is empty. Add documents to the folder and build the index first.", []

    hits = retrieve(collection, embed_text(query), query, top_k)

    sources = []
    blocks = []
    for i, (chunk, meta, dist) in enumerate(hits, start=1):
        location = _location(meta, chunk)
        blocks.append(f"[{i}] {meta['source']} ({location})\n{chunk}")
        sources.append({
            "source": meta["source"],
            "path": meta["path"],
            "file_type": meta["file_type"],
            "chunk_id": meta["chunk_id"],
            "location": location,
            "distance": round(dist, 3),
            "text": chunk,
        })
    context = "\n\n".join(blocks)

    prompt = f"""You are a helpful assistant answering questions about the user's own documents.

Answer the question using ONLY the context below. Do not use outside knowledge and do not add notes from it.
Quote numbers exactly as they appear in the context. Never estimate or guess a number.
Cite the context block(s) you used with their numbers, like [1] or [2].
If the answer is not contained in the context, say exactly:
"{NOT_FOUND}"

Context:
{context}

Question:
{query}
"""

    is_qwen = chat_model.startswith(THINKING_PREFIXES)
    if is_qwen and not think:
        prompt += "\n/no_think"  # fallback: some Ollama versions ignore think=False
    messages = [{"role": "user", "content": prompt}]
    extra = {"think": think} if chat_model.startswith(THINKING_PREFIXES) else {}
    try:
        response = chat(model=chat_model, messages=messages, **extra)
    except TypeError:  # older ollama client without the `think` argument
        response = chat(model=chat_model, messages=messages)
    answer = response.message.content or ""
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)  # qwen3 reasoning
    answer = re.sub(r"^.*</think>", "", answer, flags=re.DOTALL).strip()  # reasoning with no opening tag
    return answer, sources


# ------------------------------------------------------------------ terminal chat
def main():
    print("\nAvailable Models:")
    for key, name in AVAILABLE_MODELS.items():
        print(f"{key}. {name}")
    choice = input("Select model: ").strip()
    chat_model = AVAILABLE_MODELS.get(choice, DEFAULT_CHAT_MODEL)
    print(f"Using model: {chat_model}\n")

    build_index(rebuild="--rebuild" in sys.argv)
    last_sig = folder_signature()

    while True:
        query = input("\nMessage assistant (type exit to quit) ").strip()
        if not query:
            continue
        if query.lower() == "exit":
            break

        sig = folder_signature()  # pick up added / edited / deleted files without restarting
        if sig != last_sig:
            build_index()
            last_sig = sig

        if query.lower() in ("list documents", "what documents are loaded?",
                             "what documents do you know about?", "show documents",
                             "loaded documents"):
            docs = list_documents()
            print(f"\nDocuments loaded: {len(docs)}\n")
            for d in docs:
                print(f"- {d}")
            continue

        answer, sources = ask_rag(query, chat_model)
        print("\n===== ANSWER =====\n")
        print(answer)
        print("\n===== SOURCES =====\n")
        for i, s in enumerate(sources, start=1):
            print(f"[{i}] {s['source']} | {s['location']} | chunk {s['chunk_id']} | distance {s['distance']}")
            print(f"    {s['path']}")

    print("Exited chat loop")


if __name__ == "__main__":
    main()
