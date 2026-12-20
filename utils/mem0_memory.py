"""
CantoWork Agent — Mem0 Semantic Memory Layer
Replaces the old cognee knowledge graph. Fully $0 stack:
- Extraction LLM : Groq free tier (openai/gpt-oss-20b, ~1000 tok/s)
- Embeddings     : local fastembed (ONNX, offline, no API calls)
- Vector storage : local Qdrant files on D: (no server, no cloud)

Design rules (carried over from the cognee layer):
- Never block the conversation: writes are fire-and-forget on a
  dedicated worker thread.
- Never break CantoWork: if mem0 is missing or misconfigured, every call
  becomes a silent no-op / empty result.
"""

import os
import re
import threading
import time
import concurrent.futures
from typing import List, Optional

from utils.logger import get_logger

log = get_logger(__name__)

# all-MiniLM-L6-v2 outputs 384-dim vectors — Qdrant needs this up front.
EMBEDDING_DIMS = 384
SEARCH_TIMEOUT_S = 12.0


class Mem0Memory:
    """Per-user semantic memory backed by Mem0 (OSS). Safe to use even when
    mem0 is unavailable (all methods degrade to no-ops)."""

    def __init__(self):
        self._memory = None                  # mem0 Memory instance
        self._user_id = "default"
        self._available: Optional[bool] = None  # None = not yet probed
        self._ready_event = threading.Event()
        self._init_lock = threading.Lock()
        self._model_swapped = False          # one-shot fallback-model swap
        # Ordered single worker so memory writes never interleave.
        self._write_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="mem0-write")
        self._read_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="mem0-read")

    # ── lifecycle ────────────────────────────────────────────────

    def initialize_for_user(self, user_name: str):
        """Called by SmartMemoryManager once the user is known. Heavy setup
        (mem0 import, first embedding-model download) runs on a background
        thread so login is never delayed."""
        safe = re.sub(r"[^a-zA-Z0-9_]", "_", user_name.strip().lower()) or "default"
        self._user_id = f"jarvis_{safe}"

        def _init():
            # wait until the app has opened: importing mem0/qdrant/fastembed takes
            # seconds of CPU that would otherwise slow start-up. Anything that needs
            # memory sooner loads it on demand (_ensure_ready).
            time.sleep(15)
            if self._ensure_ready():
                log.info(f"Mem0 semantic memory ready (user_id: {self._user_id})")

        threading.Thread(target=_init, name="mem0-init", daemon=True).start()

    def wait_ready(self, timeout: float = 0.0) -> bool:
        """True once mem0 is usable. timeout=0 → non-blocking check."""
        if self._available is not None:
            return self._available
        if timeout <= 0:
            return False
        self._ready_event.wait(timeout)
        return bool(self._available)

    def _ensure_ready(self) -> bool:
        with self._init_lock:
            if self._available is not None:
                return self._available
            ok = self._do_init()
            self._available = ok
            self._ready_event.set()
            return ok

    def _build_config(self, model: str) -> dict:
        """Mem0 config — every component is free:
        LLM = Groq free tier via its native provider (GROQ_API_KEY),
        embedder = local fastembed, vector store = local Qdrant files."""
        import config

        from utils.osutil import store_dir
        root = getattr(config, "MEM0_DATA_ROOT", None) or store_dir("mem0-data", r"D:\mem0-data")
        os.makedirs(root, exist_ok=True)
        return {
            "llm": {
                "provider": "groq",
                "config": {
                    "model": model,
                    "api_key": config.GROQ_API_KEY,
                    "temperature": 0.0,
                    "max_tokens": 2000,
                },
            },
            "embedder": {
                "provider": "fastembed",
                "config": {
                    "model": getattr(
                        config, "MEM0_EMBEDDER_MODEL",
                        "sentence-transformers/all-MiniLM-L6-v2"),
                    "embedding_dims": EMBEDDING_DIMS,
                },
            },
            "vector_store": {
                "provider": "qdrant",
                "config": {
                    "collection_name": "jarvis_memory",
                    "path": os.path.join(root, "qdrant"),
                    "embedding_model_dims": EMBEDDING_DIMS,
                    "on_disk": True,
                },
            },
        }

    def _do_init(self) -> bool:
        try:
            # No telemetry, no cloud phone-home.
            os.environ.setdefault("MEM0_TELEMETRY", "False")
            os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
            # Reuse the embedding-model cache from the cognee era (D: drive,
            # C: is nearly full). Must be set before fastembed first loads.
            from utils.osutil import store_dir
            model_cache = os.environ.get("CANTO_MODEL_CACHE") or store_dir("hf-cache", r"D:\hf-cache")
            os.environ.setdefault("HF_HOME", model_cache)
            os.environ.setdefault("FASTEMBED_CACHE_PATH", model_cache)
            import config  # loads .env
            if not config.GROQ_API_KEY:
                log.warning("Mem0 disabled — GROQ_API_KEY is not set.")
                return False
            # With an old MSVCP140.dll already loaded (winrt's copy, when
            # nothing preloaded the system one), onnxruntime's DLL init fails
            # and Windows freezes the whole process while it does. Skip it.
            from utils.osutil import MSVC_MIN_FOR_ONNX, loaded_msvcp140_version
            rt = loaded_msvcp140_version()
            if rt and rt[:2] < MSVC_MIN_FOR_ONNX:
                log.warning("Mem0 unavailable — semantic memory disabled: an old MSVC "
                            f"runtime ({'.'.join(map(str, rt))}) is loaded, onnxruntime "
                            "needs 14.40+ (start CantoWork via cantowork.py).")
                return False
            from mem0 import Memory

            model = getattr(config, "MEM0_LLM_MODEL", "openai/gpt-oss-20b")
            cfg = self._build_config(model)
            self._memory = Memory.from_config(cfg)
            return True
        except Exception as e:
            # mem0 re-raises a generic "not installed" ImportError; the real
            # reason (DLL load failure, version clash…) is in __context__.
            cause = e.__cause__ or e.__context__
            extra = f" (cause: {type(cause).__name__}: {cause})" if cause else ""
            log.warning(f"Mem0 unavailable — semantic memory disabled: {e}{extra}")
            return False

    def _swap_fallback_model(self):
        """One-shot: point the existing mem0 instance at the fallback Groq
        model if the primary (gpt-oss-20b) starts erroring (deprecation /
        quota). Rebuilding the whole Memory would try to open a second
        local Qdrant client on the same folder — so just swap the model."""
        if self._model_swapped:
            return
        self._model_swapped = True
        try:
            import config
            fallback = getattr(config, "MEM0_LLM_FALLBACK_MODEL",
                               "llama-3.3-70b-versatile")
            self._memory.llm.config.model = fallback
            log.info(f"Mem0 switched to fallback LLM: {fallback}")
        except Exception as e:
            log.warning(f"Mem0 fallback model swap failed: {e}")

    # ── writes (fire-and-forget) ─────────────────────────────────

    def add_text(self, text: str, kind: str = "fact", infer: bool = False):
        """Queue a memory for storage. Returns immediately.

        infer=False (default): store the text verbatim — pure local
        embed + vector write, zero LLM calls, instant and $0. CantoWork's
        brain already curates what gets saved, so the LLM extraction
        pass (which burns ~9K tokens per call — more than Groq's free
        8K TPM) is skipped. infer=True forces mem0's LLM extraction.
        """
        text = (text or "").strip()
        if not text or not self.wait_ready():
            return  # not ready yet — the JSON layer still has it

        payload = f"[{kind}] {text}"
        self._write_pool.submit(self._add_blocking, payload, infer)

    def _add_blocking(self, payload: str, infer: bool = False):
        try:
            self._memory.add(
                [{"role": "user", "content": payload}],
                user_id=self._user_id,
                infer=infer,
            )
        except Exception as e:
            msg = str(e)
            log.warning(f"Mem0 add failed: {msg[:200]}")
            if infer:
                # LLM path: a deprecation/quota error deserves one retry
                # on the fallback model before giving up on this write.
                self._swap_fallback_model()
                try:
                    self._memory.add(
                        [{"role": "user", "content": payload}],
                        user_id=self._user_id,
                        infer=True,
                    )
                except Exception as e2:
                    log.warning(f"Mem0 add retry failed: {str(e2)[:200]}")

    def ingest_blocking(self, texts: List[str], timeout: float = 1800.0):
        """Add many memories synchronously (migration / smoke tests)."""
        texts = [t.strip() for t in texts if t and t.strip()]
        if not texts:
            return
        if not self._ensure_ready():
            raise RuntimeError("Mem0 is not available — check install/config.")

        def _run():
            for t in texts:
                self._add_blocking(t, infer=False)

        fut = self._write_pool.submit(_run)
        fut.result(timeout=timeout)

    # ── reads ────────────────────────────────────────────────────

    def search(self, query: str, top_k: int = 5, deep: bool = False,
               timeout: float = SEARCH_TIMEOUT_S) -> List[str]:
        """Semantic search over the user's memories.
        deep=True simply widens the search (top_k x2). Returns [] on any
        failure or if the layer isn't ready yet."""
        query = (query or "").strip()
        if not query or not self.wait_ready():
            return []

        limit = top_k * 2 if deep else top_k
        fut = self._read_pool.submit(self._search_blocking, query, limit)
        try:
            return fut.result(timeout=timeout)
        except Exception as e:
            log.warning(f"Mem0 search failed: {e}")
            return []

    def _search_blocking(self, query: str, limit: int) -> List[str]:
        # mem0 2.x: entity scoping goes through filters, not user_id kwargs.
        results = self._memory.search(
            query, top_k=limit, filters={"user_id": self._user_id})
        out: List[str] = []
        # mem0 returns {"results": [...]} on recent versions, a bare list on
        # older ones — handle both.
        items = results.get("results", results) if isinstance(results, dict) else results
        for item in items or []:
            if isinstance(item, dict):
                text = item.get("memory") or item.get("text") or item.get("content")
            else:
                text = getattr(item, "memory", None) or str(item)
            if text and str(text).strip():
                out.append(str(text).strip())
        return out[:limit]

    def get_all(self) -> List[str]:
        """Every stored memory for the current user (migration checks)."""
        if not self.wait_ready():
            return []
        try:
            results = self._memory.get_all(
                filters={"user_id": self._user_id}, top_k=10000)
            items = results.get("results", results) if isinstance(results, dict) else results
            return [str(i.get("memory", "")).strip() for i in items or []
                    if isinstance(i, dict) and i.get("memory")]
        except Exception as e:
            log.warning(f"Mem0 get_all failed: {e}")
            return []


# Module-level singleton, mirroring how the old cognee layer was exposed.
mem0_memory = Mem0Memory()
