"""Settings from the repository's .env file and the environment."""

from __future__ import annotations

import os
import secrets
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

GUEST_ROOT = "C:\\apprentice"


def repo_root() -> Path:
    """Directory that holds pyproject.toml and the Makefile."""
    here = Path(__file__).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "Makefile").is_file():
            return candidate
    return Path.cwd()


def read_env_file(path: Path) -> dict[str, str]:
    """Read KEY=value lines. Quotes come off only when the same mark opens and closes."""
    found: dict[str, str] = {}
    if not path.is_file():
        return found
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        found[key] = _unquote(value)
    return found


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _present(merged: Mapping[str, str], key: str) -> str | None:
    if key not in merged:
        return None
    return str(merged[key])


def _or_default(merged: Mapping[str, str], key: str, default: str) -> str:
    value = _present(merged, key)
    if value is None or value.strip() == "":
        return default
    return value.strip()


@dataclass(frozen=True)
class Settings:
    root: Path
    port: int
    var: Path
    skills: Path
    llm: str
    xai_api_key: str
    xai_base_url: str
    xai_model: str
    xai_timeout: float
    sandbox_apps: str
    allow_nets: str
    guest_root: str = GUEST_ROOT

    @property
    def database(self) -> Path:
        return self.var / "apprentice.sqlite"

    @property
    def blobs(self) -> Path:
        return self.var / "blobs"

    @property
    def guest_dir(self) -> Path:
        """Host copy of the files that run on Windows. Always the repository's guest/ folder."""
        return self.root / "guest"

    @property
    def model_enabled(self) -> bool:
        return bool(self.xai_api_key.strip()) and self.llm != "off"


def load_settings(
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Load settings. A value in the environment wins over the same key in .env.

    `environ` replaces the process environment when a test passes one. Only the
    .env file at the repository root is read.
    """
    root = (root or repo_root()).resolve()
    merged = read_env_file(root / ".env")
    source = os.environ if environ is None else environ
    for key, value in source.items():
        merged[key] = value

    port = int(_or_default(merged, "APPRENTICE_PORT", "8765"))
    timeout = float(_or_default(merged, "XAI_TIMEOUT", "45"))
    llm = _or_default(merged, "APPRENTICE_LLM", "auto").lower()
    var = Path(_or_default(merged, "APPRENTICE_VAR", str(root / "var")))
    skills = Path(_or_default(merged, "APPRENTICE_SKILLS", str(root / "skills")))
    if not var.is_absolute():
        var = root / var
    if not skills.is_absolute():
        skills = root / skills

    settings = Settings(
        root=root,
        port=port,
        var=var,
        skills=skills,
        llm=llm,
        xai_api_key=(_present(merged, "XAI_API_KEY") or "").strip(),
        xai_base_url=_or_default(merged, "XAI_BASE_URL", "https://api.x.ai/v1"),
        xai_model=_or_default(merged, "XAI_MODEL", "grok-4.7"),
        xai_timeout=timeout,
        sandbox_apps=(_present(merged, "APPRENTICE_SANDBOX_APPS") or "").strip(),
        allow_nets=(_present(merged, "APPRENTICE_ALLOW_NETS") or "").strip(),
    )
    settings.var.mkdir(parents=True, exist_ok=True)
    settings.blobs.mkdir(parents=True, exist_ok=True)
    settings.skills.mkdir(parents=True, exist_ok=True)
    return settings


def guest_token(settings: Settings) -> str:
    """40 hex characters in var/guest_token, created once and kept."""
    path = settings.var / "guest_token"
    if path.is_file():
        token = path.read_text(encoding="ascii").strip()
    else:
        token = secrets.token_hex(20)
        path.write_text(token, encoding="ascii")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return token
