"""Runtime configuration, feature flags, and version metadata."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

USD_TO_INR = 88.0  # finance's planning rate
PROMPT_VERSION = "v2.0-deterministic-masked"
POLICY_VERSION = "3.2"


def _env_flag(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class FeatureFlags:
    line_item_math: bool = False
    future_invoice_date: bool = False
    ocr_gstin_suspect: bool = False
    strict_automation_note: bool = False
    domestic_foreign_currency: bool = False

    def active_flags(self) -> list[str]:
        out = []
        if self.line_item_math:
            out.append("LEDGERLINE_FLAG_LINE_ITEM_MATH")
        if self.future_invoice_date:
            out.append("LEDGERLINE_FLAG_FUTURE_INVOICE_DATE")
        if self.ocr_gstin_suspect:
            out.append("LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT")
        if self.strict_automation_note:
            out.append("LEDGERLINE_FLAG_STRICT_AUTOMATION_NOTE")
        if self.domestic_foreign_currency:
            out.append("LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY")
        return out


def get_flags() -> FeatureFlags:
    return FeatureFlags(
        line_item_math=_env_flag("LEDGERLINE_FLAG_LINE_ITEM_MATH"),
        future_invoice_date=_env_flag("LEDGERLINE_FLAG_FUTURE_INVOICE_DATE"),
        ocr_gstin_suspect=_env_flag("LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT"),
        strict_automation_note=_env_flag("LEDGERLINE_FLAG_STRICT_AUTOMATION_NOTE"),
        domestic_foreign_currency=_env_flag("LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY"),
    )


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_model: str
    llm_fallback_model: str | None
    anthropic_api_key: str | None
    openai_base_url: str
    openai_api_key: str | None
    db_path: str
    data_dir: Path
    docs_dir: Path
    flags: FeatureFlags


def get_settings() -> Settings:
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "anthropic"),
        llm_model=os.getenv("LLM_MODEL", "gemini-3.1-flash-lite"),
        llm_fallback_model=os.getenv("LLM_FALLBACK_MODEL"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY"),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        openai_api_key=os.getenv("OPENAI_API_KEY"),
        db_path=os.getenv("LEDGERLINE_DB", str(REPO_ROOT / "backend" / "ledgerline.db")),
        data_dir=Path(os.getenv("LEDGERLINE_DATA", str(REPO_ROOT / "data"))),
        docs_dir=REPO_ROOT / "docs",
        flags=get_flags(),
    )
