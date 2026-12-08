"""Environment-backed server settings. Secrets remain server-side only."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    frontend_origin: str = "http://localhost:5173"
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    ocr_backend: str = "rapidocr"
    settle_ms: int = 750
    max_steps: int = 10

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8000")),
            frontend_origin=os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"),
            llm_base_url=os.getenv("LLM_BASE_URL", "").rstrip("/"),
            llm_model=os.getenv("LLM_MODEL", ""),
            llm_api_key=os.getenv("LLM_API_KEY", ""),
            ocr_backend=os.getenv("OCR_BACKEND", "rapidocr").lower(),
            settle_ms=max(0, min(int(os.getenv("SETTLE_MS", "750")), 10_000)),
            max_steps=10,
        )


settings = Settings.from_env()