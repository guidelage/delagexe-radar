"""Carrega .env e arquivos YAML de config."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "radar.db"

load_dotenv(ROOT / ".env")

HTTP_HEADERS = {"User-Agent": "delagexe-radar/0.1 (+personal research tool)"}


def env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def load_yaml(filename: str) -> dict:
    with open(CONFIG_DIR / filename, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_voice_dna() -> str:
    return (CONFIG_DIR / "voice_dna.md").read_text(encoding="utf-8")
