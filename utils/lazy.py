"""
Load a heavy library the first time it's actually used, not at start-up.

    pd = lazy_module("pandas")      # costs nothing here
    pd.read_csv(path)               # pandas is imported now

Start-up imports were most of the time the app took to open (pandas,
matplotlib, Word/Excel writers, WhatsApp's client), and most sessions never
touch them. If the library isn't installed, the ImportError surfaces at the
first use instead of at start-up.
"""

from __future__ import annotations

import importlib
import threading
from types import ModuleType


class _LazyModule(ModuleType):
    def __init__(self, name: str):
        super().__init__(name)
        self.__dict__["_lazy_name"] = name
        self.__dict__["_lazy_mod"] = None
        self.__dict__["_lazy_lock"] = threading.Lock()

    def _load(self):
        mod = self.__dict__["_lazy_mod"]
        if mod is None:
            with self.__dict__["_lazy_lock"]:
                mod = self.__dict__["_lazy_mod"]
                if mod is None:
                    mod = importlib.import_module(self.__dict__["_lazy_name"])
                    self.__dict__["_lazy_mod"] = mod
        return mod

    def __getattr__(self, attr):
        return getattr(self._load(), attr)

    def __repr__(self):
        return f"<lazy module {self.__dict__['_lazy_name']!r}>"


def lazy_module(name: str) -> ModuleType:
    return _LazyModule(name)
