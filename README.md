# Ask my computer

A fully local document assistant. Ask questions in plain language about your PDF, Word, Excel and
PowerPoint files and get an answer that cites the file and the page / slide / sheet. Nothing leaves
your computer: Ollama runs the models, ChromaDB stores the index, files are read in place (never copied or uploaded).

If the answer is not in your files, it says **"I couldn't find this information in the provided documents."** instead of guessing.

## Repository contents
| File | Purpose |
|---|---|
| `local_rag.py` | The engine: indexing, retrieval, answering (also a terminal chat) |
| `xlsx_rows.py` | Row-by-row Excel reader (each row keeps its column headers) |
| `assistant_app.py` | Streamlit chat UI |
| `config.json` | Folders, models, top_k: the only file you need to edit |
| `offline_check.py` | Proof that it works with the network off |
| `run_eval.py`, `testset.json`, `testset_xlsx.json` | Test set and scorer |
| `eval_final2.json` | Final scored run (13 questions, both models) |
| `run_app.bat` | Windows launcher |

`test_documents/` is not in the repository (private files). Put your own PDF / Word / Excel / PowerPoint
files in the folder named in `config.json`. The test set refers to the author's five files, so its scores
only reproduce with those files; replace the questions with your own to test your documents.

## 1. Install (once, with internet)
1. Install [Ollama](https://ollama.com) and Python 3.11+ (or conda).
2. `pip install -r requirements.txt`
3. Download the models (internet needed only for this step):
   ```
   ollama pull bge-m3
   ollama pull qwen3:4b
   ollama pull qwen3:8b      # optional, more accurate but slower
   ```
4. Run the app once online so Docling caches its reading models, then it works offline.

## 2. Configure your folders
Edit `config.json`:
```json
{ "folders": ["test_documents", "C:/Users/me/Documents/Reports"],
  "chat_model": "qwen3:4b", "models": ["qwen3:4b", "qwen3:8b"], "top_k": 4 }
```
Folders are searched recursively. Add, edit or delete a file and the assistant picks it up on the
next question: only the changed file is re-indexed, never everything.

## 3. Run
- Double-click `run_app.bat`, or `streamlit run assistant_app.py --browser.gatherUsageStats false`
- Terminal version: `python local_rag.py` (`--rebuild` wipes and rebuilds the index)
- Offline proof: switch Wi-Fi off, then `python offline_check.py`

## 4. Pick a model
| Model | Use it when |
|---|---|
| qwen3:4b (default) | Best speed / accuracy balance, thinking mode optional |
| qwen3:8b | Most accurate, slower |
| gemma3:4b, llama3.2:3b, qwen3:1.7b | Lighter alternatives for weak machines |

Change the list in `config.json`. Re-run the test set with `python run_eval.py --models qwen3:4b qwen3:8b`.

## 5. How it works
Files -> Docling (PDF/DOCX/PPTX) or row-wise reader (XLSX) -> 1000-char chunks -> bge-m3 embeddings -> ChromaDB.
A question is embedded, the 4 closest chunks (plus exact-name matches such as "Kuwait") are given to the
model with strict rules: answer only from the context, quote numbers exactly, cite blocks, else "not found".
Sidebar: model picker, thinking mode, "Show retrieved chunks" debug view, "Forget this folder" privacy button.

## 6. Test set: baseline vs this assistant
13 real questions (10 answerable with expected source file, 3 unanswerable), hand-graded against the files.

| System | Score |
|---|---|
| Step 1 baseline: AnythingLLM (qwen3:8b) | 8 / 13 |
| Step 1 baseline: AnythingLLM (qwen3:4b) | 11 / 13 |
| This assistant (qwen3:8b, thinking on) | 13 / 13 (avg 28 s per question) |
| This assistant (qwen3:4b, thinking on) | 13 / 13 (avg 15 s per question) |

Details: see the "Local RAG vs AnythingLLM" comparison document.

## Known limits
- Word files have no page numbers, so they are cited as "whole document".
- Scanned PDFs without text need OCR (not tested).
- Spreadsheets are read one row per chunk; very large sheets index slowly the first time.
