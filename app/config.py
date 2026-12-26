"""Configuration par variables d'environnement uniquement.

Aucun secret dans le code ni dans les fichiers livrés : YOUTUBE_API_KEY et
ADMIN_TOKEN viennent de l'environnement (ou du fichier .env non versionné
chargé par Docker Compose / systemd).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, "").strip() or default)
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8080
    data_dir: str = "data"
    config_dir: str = "config"
    youtube_api_key: str = ""
    admin_token: str = ""
    # Budget DUR (auto + admin) par jour Pacifique et par vie de processus :
    # 42 = 2 actualisations complètes (21 recherches chacune), sous la
    # limite Google de 100. Adapté au système de fichiers éphémère de
    # Render gratuit : le compteur mémoire repart à zéro à chaque réveil
    # (risque résiduel documenté dans le README, aucune garantie possible
    # sans persistance).
    search_daily_budget: int = 42
    # Plafond des seules actualisations automatiques (à la demande) ;
    # borné en plus par le budget dur ci-dessus, admin inclus.
    auto_search_daily_budget: int = 42
    units_daily_budget: int = 9000  # unités autres endpoints/jour (limite Google : 10000)
    max_results_per_search: int = 10
    # Catalogue non vide considéré périmé après ce délai (déclenche une
    # actualisation à la demande, sous cooldown/fenêtre/budget).
    catalog_stale_hours: float = 12.0
    # Cooldown minimal entre deux tentatives automatiques (succès ou échec).
    auto_refresh_cooldown_hours: float = 6.0
    # > 0 : planificateur interne de vérification périodique (inutile sur
    # Render gratuit où le processus dort ; 0 = à la demande uniquement,
    # mécanisme principal). La cadence réelle est gouvernée par
    # catalog_stale_hours / cooldown / fenêtre 6 h / budget.
    refresh_interval_hours: float = 24.0
    initial_refresh_delay_seconds: int = 3600
    rate_limit_per_minute: int = 120
    cors_allowed_origins: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_env(cls) -> "Config":
        def _float_env(name: str, default: float) -> float:
            try:
                return max(0.0, float(os.environ.get(name, "") or default))
            except ValueError:
                return default

        interval = _float_env("REFRESH_INTERVAL_HOURS", 24.0)
        origins = tuple(
            origin.strip()
            for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
            if origin.strip()
        )
        return cls(
            host=os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=_int_env("PORT", 8080, 1, 65535),
            data_dir=os.environ.get("DATA_DIR", "data").strip() or "data",
            config_dir=os.environ.get("CONFIG_DIR", "config").strip() or "config",
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY", "").strip(),
            admin_token=os.environ.get("ADMIN_TOKEN", "").strip(),
            search_daily_budget=_int_env("SEARCH_DAILY_BUDGET", 42, 0, 100),
            auto_search_daily_budget=_int_env("AUTO_SEARCH_DAILY_BUDGET", 42, 0, 100),
            catalog_stale_hours=_float_env("CATALOG_STALE_HOURS", 12.0),
            auto_refresh_cooldown_hours=_float_env("AUTO_REFRESH_COOLDOWN_HOURS", 6.0),
            units_daily_budget=_int_env("UNITS_DAILY_BUDGET", 9000, 0, 10000),
            max_results_per_search=_int_env("MAX_RESULTS_PER_SEARCH", 10, 1, 50),
            refresh_interval_hours=max(0.0, interval),
            initial_refresh_delay_seconds=_int_env(
                "INITIAL_REFRESH_DELAY_SECONDS", 3600, 0, 7 * 86400
            ),
            rate_limit_per_minute=_int_env("RATE_LIMIT_PER_MINUTE", 120, 1, 100_000),
            cors_allowed_origins=origins,
        )


def load_channel_list(config_dir: str | Path, filename: str) -> list:
    """Charge config/trusted_channels.json ou blocked_channels.json.

    Format documenté : {"channels": [{"channelId": "UC…", "name": "Nom exact"}]}
    (channelId et/ou name). Une simple liste est aussi acceptée.
    Fichier absent ou illisible -> liste vide (jamais d'erreur fatale).
    Relu à chaque actualisation : éditable sans redémarrage.
    """
    path = Path(config_dir) / filename
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        channels = data.get("channels")
        return channels if isinstance(channels, list) else []
    return data if isinstance(data, list) else []
