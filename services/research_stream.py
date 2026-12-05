"""Deliver incremental summary updates and the saved research result."""

import json
import logging
from contextvars import ContextVar, copy_context
from queue import Empty, Queue
from threading import Thread
from typing import Callable

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

logger = logging.getLogger(__name__)

summary_preview: ContextVar[Callable[[str], None] | None] = ContextVar(
    "summary_preview", default=None
)


step_progress: ContextVar[Callable[[str, str], None] | None] = ContextVar(
    "step_progress", default=None
)


def research_events(run_research):
    events = Queue()

    def publish_summary(text):
        events.put({"type": "summary", "text": text})

    def publish_progress(step, status):
        events.put({"type": "progress", "step": step, "status": status})

    def run():
        progress_token = step_progress.set(publish_progress)
        token = summary_preview.set(publish_summary)
        try:
            result = jsonable_encoder(run_research())
            events.put({"type": "result", "result": result})
        except HTTPException as error:
            events.put({"type": "error", "status": error.status_code})
        except Exception:
            logger.exception("Streaming research failed")
            events.put({"type": "error", "status": 500})
        finally:
            summary_preview.reset(token)
            step_progress.reset(progress_token)

    context = copy_context()

    def stream():
        Thread(target=context.run, args=(run,), daemon=True).start()
        while True:
            try:
                event = events.get(timeout=10)
            except Empty:
                event = {"type": "heartbeat"}
            yield json.dumps(event) + "\n"
            if event["type"] in {"result", "error"}:
                return

    return stream()
