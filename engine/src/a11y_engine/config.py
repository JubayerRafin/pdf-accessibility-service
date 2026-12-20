"""Settings, read from environment variables prefixed with A11Y_."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelPrice(BaseSettings):
    """US dollars per million tokens."""

    input: float
    output: float


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="A11Y_", env_file=".env", extra="ignore")

    # Storage and data
    data_dir: Path = Path("./var")
    database_url: str = "sqlite:///./var/jobs.db"
    redis_url: str = "redis://localhost:6379/0"
    signing_secret: str = Field(default="dev-only-change-me", min_length=8)
    public_base_url: str = "http://localhost:8000"
    site_url: str = "http://localhost:3000"  # the website; access links point at {site_url}/upload
    upload_url_ttl_s: int = 900
    download_url_ttl_s: int = 3600
    # Every uploaded file, fixed file and report is deleted this many days after upload
    # (`a11y-engine purge`, run by the janitor service). Originals go sooner: when the review
    # is recorded.
    output_retention_days: int = Field(default=7, ge=1, le=90)

    # Limits (the worker also enforces memory and time limits at the container level)
    max_upload_bytes: int = 50 * 1024 * 1024
    max_pages: int = 500
    job_timeout_s: int = 600

    # Online flow for pilot clients (see docs/decisions/0012-online-flow.md)
    accepting_orders: bool = True  # the pause switch: False refuses new batches politely
    pause_message: str = "We are not taking new files right now. Please try again later."
    max_zip_bytes: int = 200 * 1024 * 1024
    max_zip_uncompressed_bytes: int = 500 * 1024 * 1024
    max_zip_entries: int = 500  # entries of any kind in one ZIP
    max_zip_ratio: int = 100  # uncompressed / compressed, per entry; more looks like a ZIP bomb
    max_files_per_batch: int = 50
    files_per_day: int = 200  # per client, unless the client has its own number
    batches_per_day: int = 50  # per client
    access_link_days: int = 60  # how long a new pilot access link works
    rate_per_minute: int = 120  # API calls per client (or per address before sign-in)
    auth_failures_per_minute: int = 10  # wrong access codes per address
    # The plain /v1/uploads and /v1/jobs endpoints take files from anyone. Off in production:
    # clients send files through /v1/client with an access link.
    anonymous_jobs: bool = False

    # Pricing for quotes. Placeholder numbers until pricing is decided.
    price_per_page_usd: float = 1.50
    min_order_usd: float = 9.00

    # Embed same-width free fonts (Liberation, Carlito, Caladea, URW's Nimbus, Gelasio) for
    # fonts the file does not carry; see docs/decisions/0011-embed-free-fonts.md and 0015.
    # A11Y_FONT_DIRS lists where to find them (default: /usr/share/fonts and
    # /usr/local/share/fonts); Gelasio ships with the engine in a11y_engine/fonts.
    embed_fonts: bool = True

    # veraPDF CLI, for example "verapdf" or a java -cp command (see docs/runbook.md)
    # tables (ADR 11), all on CPU. "docling": Docling fast mode first, SLANet-plus for the
    # pages it cannot take; "slanet-plus": the light reader alone. Off: tables stay paragraphs.
    # Docling's models are read from A11Y_TABLE_MODELS_DIR (the image fills it at build time).
    tables_enabled: bool = True
    table_detector: str = "docling"
    table_threads: int = 3  # CPU threads for the table models; leave one core for the rest
    table_docling_budget_s: float = 240.0  # then the rest of a long file goes to SLANet-plus
    table_docling_min_free_mb: float = 1500.0  # less free memory than this: SLANet-plus only

    # OCR for scanned pages (ADR 16), on CPU: Tesseract first, PaddleOCR when Tesseract is
    # unsure. Model files are read from A11Y_OCR_MODELS_DIR (the image fills it at build time).
    ocr_enabled: bool = True
    # Tesseract languages the file may be in; the first scanned page picks one (ocr/read.py).
    # Each needs its file in the models folder.
    ocr_languages: str = "eng+spa"
    ocr_threads: int = 3
    ocr_hybrid_below: float = 0.92  # Tesseract confidence under which PaddleOCR reads the page
    ocr_budget_s: float = 420.0  # then the remaining scanned pages are left for the reviewer

    verapdf_cmd: str = "verapdf"
    verapdf_timeout_s: int = 180

    # Claude: the model for each judgment step comes from here, never from code.
    # None: on when ANTHROPIC_API_KEY is set. Without Claude, files are still tagged and the
    # reviewer writes the alt text.
    claude_enabled: bool | None = None
    claude_max_figures: int = 40  # per file, to cap cost on picture-heavy files
    # Spending caps in US dollars (ADR 14). Each call is priced before it is sent; a call
    # that would pass a cap is not sent and the picture keeps its placeholder for the
    # reviewer. Per file covers every Claude call for one file (one job). Per day is shared
    # by all workers through a small ledger in data_dir; 0 turns that cap off.
    claude_max_usd_per_file: float = 1.00
    claude_max_usd_per_day: float = 20.00
    claude_estimate_output_tokens: int = 3000  # thinking + answer, for the price before a call
    claude_timeout_s: float = 120.0  # per request; the SDK retries timeouts and 429/5xx
    claude_max_retries: int = 3
    claude_min_figure_pt: float = 6.0  # smaller pictures (spacers, dots) are not sent
    claude_order_check_below: float = 0.9  # run the reading-order check under this agreement
    claude_default_model: str = "claude-opus-5-5"
    claude_step_models: dict[str, str] = Field(default_factory=dict)
    claude_effort: str = "medium"
    claude_max_tokens: int = 16000
    claude_fallbacks: bool = True
    claude_prices: dict[str, ModelPrice] = Field(
        default_factory=lambda: {
            "claude-opus-5-5": ModelPrice(input=4.0, output=20.0),
            "claude-sonnet-5-5": ModelPrice(input=2.0, output=10.0),
            "claude-haiku-5-5": ModelPrice(input=0.10, output=0.50),
            # models a refusal fallback may answer from
            "claude-opus-5": ModelPrice(input=5.0, output=25.0),
            "claude-opus-4-8": ModelPrice(input=5.0, output=25.0),
            "claude-sonnet-5": ModelPrice(input=2.0, output=10.0),
        }
    )

    # Review console: requests must carry this token. Empty turns the review endpoints off.
    reviewer_token: str = ""
    review_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    # where the website (upload page) is served from, for CORS; same origin needs nothing
    site_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    @property
    def claude_on(self) -> bool:
        if self.claude_enabled is not None:
            return self.claude_enabled
        return bool(os.environ.get("ANTHROPIC_API_KEY"))

    def model_for(self, step: str) -> str:
        return self.claude_step_models.get(step, self.claude_default_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
