"""Canto Notebook — a source-grounded study notebook (CantoWork's take on
notebook-style research tools).

A notebook holds sources (files, web pages, YouTube videos, pasted text,
audio). Chat answers only from those sources with numbered citations, and
the Studio turns them into audio overviews, explainer videos, slide decks,
mind maps, reports, flashcards, quizzes, infographics and data tables.

Modules:
  store.py      notebooks on disk, events, the job runner (`notebooks`)
  llm.py        model calls over the CantoWork model pool (fallback + waits)
  sources.py    reading every source type, chunking, passage search
  chat.py       grounded chat with citations and live activity steps
  research.py   Fast / Deep Research: find web sources for a topic
  studio.py     every Studio generator
  explainer.py  the code-built HyperFrames explainer video template
  infographic.py the code-built infographic layouts (10 styles)
"""
