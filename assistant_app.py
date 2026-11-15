"""
Ask my computer - fully local document assistant (Streamlit UI).

    streamlit run assistant_app.py --browser.gatherUsageStats false
(or just double-click run_app.bat)
"""
import os
import subprocess
import sys
import time

import streamlit as st
import local_rag as rag

st.set_page_config(page_title="Ask my computer", page_icon="🔒", layout="centered")

def open_file(path):
    """Open the cited file in its default app (Word, Acrobat, Excel...)."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        st.warning(f"Could not open the file: {e}")


def choose_folder():
    """Show the native folder picker on the computer running Streamlit."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        selected = filedialog.askdirectory(title="Choose a folder to add")
        root.destroy()
        return selected or None
    except Exception as e:
        st.error(f"Could not open the folder picker: {e}")
        return None


def active_folder():
    folders = list(rag.FOLDERS)
    if not folders:
        return None
    configured = rag.CONFIG.get("active_folder")
    normalized = os.path.normcase(os.path.abspath(configured)) if configured else None
    return normalized if normalized in folders else folders[0]


def persist_active(folder):
    rag.CONFIG["active_folder"] = folder
    rag._save_config()


def sync_index(folder, force=False):
    """Index only the active folder; unchanged files are skipped."""
    sig = rag.folder_signature([folder])
    state_key = "sig::" + folder
    if force or sig != st.session_state.get(state_key):
        first = state_key not in st.session_state
        with st.spinner("Reading and indexing this folder…" if first else "Folder changed - updating its index…"):
            summary = rag.build_index(folder=folder, log=lambda *_: None)
        st.session_state[state_key] = sig
        changed = summary["indexed"] + summary["removed"]
        if changed:
            st.toast(f"Index updated: {summary['indexed']} new/changed, {summary['removed']} removed")


def render_sources(sources, key, debug):
    if not sources:
        return
    with st.expander(f"Sources ({len(sources)})", expanded=False):
        for i, source in enumerate(sources, start=1):
            c1, c2 = st.columns([5, 1])
            c1.markdown(f"**[{i}] {source['source']}** · {source['location']}  \n`{source['path']}`")
            if c2.button("Open", key=f"{key}-open-{i}"):
                open_file(source["path"])
            if debug:
                st.caption(f"distance {source['distance']} · chunk {source['chunk_id']}")
                st.code(source["text"], language=None)


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Settings")
    models = list(rag.AVAILABLE_MODELS.values())
    default_idx = models.index(rag.DEFAULT_CHAT_MODEL) if rag.DEFAULT_CHAT_MODEL in models else 0
    model = st.selectbox("Model", models, index=default_idx,
                         help="Edit config.json to change this list.")
    supports_thinking = model.startswith(rag.THINKING_PREFIXES)
    think = st.toggle("Thinking mode", value=False, disabled=not supports_thinking,
                      help="Slower but more careful. Only Qwen3 models support it.")
    debug = st.toggle("Show retrieved chunks", value=False,
                      help="Shows the exact text the model was given, with distance.")

    st.divider()
    st.subheader("Document folders")
    folders = list(rag.FOLDERS)
    if folders:
        current = active_folder()
        selected = st.selectbox("Active folder", folders,
                                index=folders.index(current),
                                format_func=lambda p: os.path.basename(os.path.normpath(p)) or p,
                                help="The document list and every question use only this folder.")
        if selected != current:
            persist_active(selected)
            st.session_state["messages"] = []
            st.rerun()
        st.caption(selected)
    else:
        selected = None
        st.info("Add a folder to begin.")

    if st.button("＋ Add folder", use_container_width=True):
        chosen = choose_folder()
        if chosen:
            try:
                chosen = rag.add_folder(chosen)
                persist_active(chosen)
                st.session_state["messages"] = []
                # Immediate first scan/index after selection, with progress indicator.
                with st.spinner("Reading and indexing the new folder…"):
                    summary = rag.build_index(folder=chosen, log=lambda *_: None)
                st.session_state["sig::" + chosen] = rag.folder_signature([chosen])
                st.success(f"Folder added. {summary['indexed']} file(s) indexed; {summary['skipped']} unchanged.")
                st.rerun()
            except Exception as e:
                st.error(f"Could not add that folder: {e}")

    if selected:
        sync_index(selected)
        docs = rag.list_documents(selected)
        st.subheader(f"Documents ({len(docs)})")
        if docs:
            for i, doc in enumerate(docs):
                menu_key = f"doc_menu_{i}"
                pending_key = f"doc_delete_pending_{i}"
                doc_col, menu_col = st.columns([0.88, 0.12], vertical_alignment="center")
                doc_col.caption(f"• {doc}")
                with menu_col:
                    if st.button("⋮", key=f"doc_actions_{i}", help=f"Chat actions for {doc}",
                                 type="tertiary"):
                        st.session_state["open_doc_menu"] = (
                            None if st.session_state.get("open_doc_menu") == menu_key else menu_key
                        )
                        st.rerun()

                if st.session_state.get("open_doc_menu") == menu_key:
                    with st.container(border=True):
                        if st.button("Delete document", key=f"doc_delete_start_{i}",
                                     type="secondary", use_container_width=True):
                            st.session_state[pending_key] = True
                            st.rerun()

                if st.session_state.get(pending_key):
                    with st.container(border=True):
                        st.caption(f"Remove **{doc}** from the app? The original file on disk will not be deleted.")
                        confirm_col, cancel_col = st.columns(2)
                        if confirm_col.button("Confirm delete", key=f"doc_delete_confirm_{i}",
                                              type="primary", use_container_width=True):
                            rag.remove_document(selected, doc)
                            st.session_state.pop(pending_key, None)
                            st.session_state.pop("open_doc_menu", None)
                            st.session_state["messages"] = []
                            st.toast("Document removed from the app. The original file is still on your computer.")
                            st.rerun()
                        if cancel_col.button("Cancel", key=f"doc_delete_cancel_{i}",
                                              use_container_width=True):
                            st.session_state.pop(pending_key, None)
                            st.rerun()
        else:
            st.caption("No supported documents found in this folder yet.")

        if st.button("Re-scan now", use_container_width=True):
            # Re-scan explicitly opts previously hidden files back into the app.
            rag.clear_excluded_documents(selected)
            st.session_state.pop("sig::" + selected, None)
            sync_index(selected, force=True)
            st.rerun()

        with st.expander("Remove folder from app"):
            st.caption("This removes the folder and its local search index from the app. Files on disk are never deleted.")
            confirm_remove = st.checkbox("I understand that this folder will be removed from the app", key="confirm_remove_folder")
            if st.button("Remove selected folder", type="primary", disabled=not confirm_remove):
                removed_count = rag.remove_folder(selected)
                st.session_state.pop("confirm_remove_folder", None)
                st.session_state["messages"] = []
                st.success(f"Folder removed. {removed_count} indexed chunk(s) removed. Your files were not touched.")
                st.rerun()

    with st.expander("Privacy"):
        st.caption("Everything runs on this computer. Files are read in place, never uploaded or copied. "
                   "Only text chunks are stored in the local `chroma_db` folder.")

    if st.button("Clear chat", use_container_width=True):
        st.session_state["messages"] = []
        st.rerun()


# ------------------------------------------------------------------ chat
st.title("Ask my computer")
st.caption("Answers come only from the active folder, run fully offline, and cite file and page.")

if "messages" not in st.session_state:
    st.session_state["messages"] = []

for n, msg in enumerate(st.session_state["messages"]):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_sources(msg.get("sources"), f"h{n}", debug)
            if msg.get("meta"):
                st.caption(msg["meta"])

current_docs = rag.list_documents(selected) if selected else []
if not selected:
    st.info("No folder selected. Add a folder from the sidebar to get started.")
elif not current_docs:
    st.info("No documents indexed yet. Add PDF, Word, Excel or PowerPoint files to the active folder, or choose another folder.")

question = st.chat_input("Ask about documents in the active folder…", disabled=not current_docs)
if question:
    st.session_state["messages"].append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking…" if think else "Searching the active folder…"):
            t0 = time.time()
            try:
                answer, sources = rag.ask_rag(question, model, rag.TOP_K, think=think, folder=selected)
            except Exception as e:
                answer, sources = (f"Something went wrong: {e}\n\nIs Ollama running, and is the model "
                                   f"`{model}` installed (`ollama list`)?"), []
            secs = time.time() - t0
        st.markdown(answer)
        not_found = rag.NOT_FOUND.lower()[:25] in answer.lower().replace("’", "'")
        if not_found and not debug:
            sources = []
        meta = f"{model}{' · thinking' if think and supports_thinking else ''} · {secs:.1f}s"
        key = f"h{len(st.session_state['messages'])}"
        render_sources(sources, key, debug)
        st.caption(meta)

    st.session_state["messages"].append(
        {"role": "assistant", "content": answer, "sources": sources, "meta": meta})


