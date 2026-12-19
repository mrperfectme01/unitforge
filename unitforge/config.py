"""Runtime settings, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: os.getenv("UNITFORGE_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.getenv("UNITFORGE_EFFORT", "high"))
    offline: bool = field(default_factory=lambda: _bool("UNITFORGE_OFFLINE"))
    sandbox: str = field(default_factory=lambda: os.getenv("UNITFORGE_SANDBOX", "local"))  # local | docker
    sandbox_image: str = field(default_factory=lambda: os.getenv("UNITFORGE_SANDBOX_IMAGE", "unitforge-sandbox"))
    max_attempts: int = field(default_factory=lambda: int(os.getenv("UNITFORGE_MAX_ATTEMPTS", "3")))
    max_mutants: int = field(default_factory=lambda: int(os.getenv("UNITFORGE_MAX_MUTANTS", "60")))
    workers: int = field(default_factory=lambda: int(os.getenv("UNITFORGE_WORKERS", str(min(4, os.cpu_count() or 2)))))
    install_deps: bool = field(default_factory=lambda: _bool("UNITFORGE_INSTALL_DEPS", True))
    test_timeout: int = field(default_factory=lambda: int(os.getenv("UNITFORGE_TEST_TIMEOUT", "120")))
    # a repo's whole existing suite (baseline and final coverage runs) gets longer than one probe or mutant
    suite_timeout: int = field(default_factory=lambda: int(os.getenv("UNITFORGE_SUITE_TIMEOUT", "900")))
    database_url: str | None = field(default_factory=lambda: os.getenv("DATABASE_URL"))
    github_token: str | None = field(default_factory=lambda: os.getenv("GITHUB_TOKEN"))
    webhook_secret: str | None = field(default_factory=lambda: os.getenv("GITHUB_WEBHOOK_SECRET"))
    runs_dir: str = field(default_factory=lambda: os.getenv("UNITFORGE_RUNS_DIR", ""))


def settings() -> Settings:
    """Fresh settings each call, so tests and the API can change the environment."""
    return Settings()
