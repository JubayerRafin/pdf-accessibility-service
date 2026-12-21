"""Settings, read from environment variables prefixed with A11Y_."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    # Limits. Every step that reads a client's file runs in a child process with a time and a
    # memory limit (sandbox.py); the containers have their own limits underneath.
    max_upload_bytes: int = 50 * 1024 * 1024
    max_pages: int = 500
    job_timeout_s: int = 900  # wall time for one file, all stages
    job_memory_mb: int = 3200  # the worker container has 4 GB; the rest is the worker itself
    job_attempts: int = 2  # a file whose worker died (restart, power) is tried this many times
    # a running file untouched this long, whose worker is gone, is put back in line by the janitor
    stuck_after_s: int = 120
    # a file queued in the database this long but unknown to Redis is put back in line
    lost_after_s: int = 600
    sandbox: bool = True  # False runs jobs in the worker process (tests that patch stages only)
    review_timeout_s: int = 300  # a reviewer's edit, which writes the file again
    review_memory_mb: int = 1200
    render_timeout_s: int = 30  # one page picture for the review console
    render_memory_mb: int = 600
    # What intake refuses before any heavy reader opens the file (pdf/safety.py)
    max_page_side_pt: float = 14400.0  # 200 inches, the largest page the PDF format defines
    max_content_mb_per_page: int = 64  # decoded drawing instructions on one page, forms included
    max_content_mb_total: int = 512  # the same over the whole file
    max_image_mb: int = 1024  # one picture, decoded
    max_objects: int = 2_000_000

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

    # Word files (ADR 22): LibreOffice turns the fixed .docx into a tagged PDF. Empty: found
    # on PATH (soffice or libreoffice).
    soffice_cmd: str = ""
    word_timeout_s: int = 240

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

    # "Your files are ready" messages to clients, by any mail service's SMTP server. Off while
    # smtp_host or smtp_from is empty. The password goes in the server's environment only.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_user: str = ""
    smtp_password: str = Field(default="", repr=False)
    smtp_from: str = ""  # for example: PDF fixes <files@example.org>
    smtp_reply_to: str = ""

    @property
    def notices_on(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    def production_problems(self) -> list[str]:
        """Settings that are fine on a laptop but unsafe on a server anyone can reach."""
        local = ("http://localhost", "http://127.0.0.1", "http://testserver")
        if self.public_base_url.startswith(local):
            return []
        problems = []
        if self.signing_secret == "dev-only-change-me" or len(self.signing_secret) < 32:  # noqa: S105
            problems.append("A11Y_SIGNING_SECRET must be a random value of 32 characters or more")
        if self.reviewer_token and len(self.reviewer_token) < 24:
            problems.append("A11Y_REVIEWER_TOKEN must be 24 characters or more")
        if not self.public_base_url.startswith("https://"):
            problems.append("A11Y_PUBLIC_BASE_URL must start with https:// on a server")
        if self.anonymous_jobs:
            problems.append("A11Y_ANONYMOUS_JOBS must be off on a server")
        if self.notices_on and self.smtp_security == "none":
            problems.append("A11Y_SMTP_SECURITY must be starttls or ssl on a server")
        return problems

    def check_production(self) -> None:
        problems = self.production_problems()
        if problems:
            raise RuntimeError("Unsafe settings: " + "; ".join(problems))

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
