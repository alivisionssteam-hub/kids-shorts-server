"""Catalogue et état : mémoire d'abord, persistance fichier best-effort.

Adapté au système de fichiers éphémère de Render gratuit (perdu à chaque
veille/redémarrage/redéploiement, pas de disque persistant) :

- La source de vérité pendant la vie du processus est la MÉMOIRE
  (catalogue, quota du jour Pacifique, dernière erreur).
- Le disque (data/catalog.json, data/state.json) n'est qu'un cache
  best-effort : relu au démarrage s'il existe encore (utile en local /
  Docker avec volume), réécrit en écriture atomique quand c'est possible.
- Aucune erreur si data/ est absent, vide, en lecture seule, réinitialisé
  ou même impossible à créer : le serveur démarre et sert depuis la
  mémoire. Un échec d'écriture ne fait jamais échouer une requête ni une
  actualisation.
- Conséquence assumée et documentée : après une veille Render, catalogue
  et compteur quota repartent de zéro ; la première demande de catalogue
  reconstruit le catalogue (voir app/refresh.py et le README pour le
  risque quota résiduel, borné mais non nul sans persistance).
"""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # tzdata absente : repli UTC documenté dans le README
    _PACIFIC = timezone.utc


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def quota_day(now: datetime | None = None) -> str:
    """Jour de quota Google : date à Los Angeles (reset minuit Pacifique).
    Repli UTC si la base tzdata est absente de l'environnement."""
    moment = now or utc_now()
    return moment.astimezone(_PACIFIC).strftime("%Y-%m-%d")


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default: dict) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else dict(default)
    except (OSError, ValueError):
        return dict(default)


class Store:
    """État en mémoire + persistance best-effort (jamais d'erreur fatale)."""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.catalog_path = self.data_dir / "catalog.json"
        self.state_path = self.data_dir / "state.json"
        self.lock = threading.RLock()
        # Best-effort : data/ absent, en lecture seule ou incréable ne
        # doit jamais empêcher le démarrage (Render gratuit éphémère).
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        with self.lock:
            self._catalog = read_json(self.catalog_path, self._empty_catalog())
            if not isinstance(self._catalog.get("videos"), list):
                self._catalog["videos"] = []
            self._state = read_json(self.state_path, self._empty_state())
            if not isinstance(self._state.get("quotaByDate"), dict):
                self._state["quotaByDate"] = {}
            self._persist_catalog_locked()
            self._persist_state_locked()

    @staticmethod
    def _empty_catalog() -> dict:
        return {
            "generatedAt": iso_utc(utc_now()),
            "lastRefreshAt": None,
            "stale": True,
            "videos": [],
        }

    @staticmethod
    def _empty_state() -> dict:
        return {
            "quotaByDate": {},
            "lastRefreshAt": None,
            "nextRefreshAt": None,
            "lastError": None,
            "stale": True,
        }

    # --- Persistance best-effort ---------------------------------------
    def _persist_catalog_locked(self) -> None:
        try:
            atomic_write_json(self.catalog_path, self._catalog)
        except OSError:
            pass  # mémoire seule : fonctionnement normal sur éphémère

    def _persist_state_locked(self) -> None:
        quota = self._state.get("quotaByDate") or {}
        if len(quota) > 14:  # ne conserve que les 14 derniers jours
            for day in sorted(quota)[:-14]:
                quota.pop(day, None)
        try:
            atomic_write_json(self.state_path, self._state)
        except OSError:
            pass

    # --- Catalogue ------------------------------------------------------
    def load_catalog(self) -> dict:
        with self.lock:
            return copy.deepcopy(self._catalog)

    def save_catalog(self, videos: list[dict], refreshed_at: datetime) -> dict:
        payload = {
            "generatedAt": iso_utc(refreshed_at),
            "lastRefreshAt": iso_utc(refreshed_at),
            "stale": False,
            "videos": copy.deepcopy(videos),
        }
        with self.lock:
            self._catalog = payload
            self._persist_catalog_locked()
        return copy.deepcopy(payload)

    def mark_catalog_stale(self) -> None:
        with self.lock:
            self._catalog["stale"] = True
            self._persist_catalog_locked()

    # --- État / quota ---------------------------------------------------
    def load_state(self) -> dict:
        with self.lock:
            return copy.deepcopy(self._state)

    def _save_state(self, state: dict) -> None:
        with self.lock:
            self._state = copy.deepcopy(state)
            if not isinstance(self._state.get("quotaByDate"), dict):
                self._state["quotaByDate"] = {}
            self._persist_state_locked()

    def quota_today(self, now: datetime | None = None) -> dict:
        """{"searchCalls": int, "units": int} pour le jour Pacifique courant
        (compteur mémoire, persisté en best-effort)."""
        day = quota_day(now)
        entry = self.load_state()["quotaByDate"].get(day, {})
        if isinstance(entry, (int, float)):  # ancien format, toléré
            return {"searchCalls": 0, "units": int(entry)}
        if not isinstance(entry, dict):
            return {"searchCalls": 0, "units": 0}
        try:
            return {
                "searchCalls": int(entry.get("searchCalls", 0)),
                "units": int(entry.get("units", 0)),
            }
        except (TypeError, ValueError):
            return {"searchCalls": 0, "units": 0}

    def add_quota(self, search_calls: int = 0, units: int = 0,
                  now: datetime | None = None) -> dict:
        """Comptage séparé (appels search / unités), appelé AVANT l'appel
        API. En mémoire d'abord ; la persistance best-effort aide en local
        mais ne survit pas à une veille Render (risque documenté)."""
        day = quota_day(now)
        with self.lock:
            current = self.quota_today(now)
            current["searchCalls"] += int(search_calls)
            current["units"] += int(units)
            self._state.setdefault("quotaByDate", {})[day] = current
            self._persist_state_locked()
            return dict(current)

    def record_refresh_success(self, at: datetime, next_refresh_at: datetime | None) -> None:
        with self.lock:
            self._state["lastRefreshAt"] = iso_utc(at)
            self._state["nextRefreshAt"] = iso_utc(next_refresh_at)
            self._state["lastError"] = None
            self._state["stale"] = False
            self._persist_state_locked()

    def record_refresh_error(self, code: str, message: str, at: datetime,
                             next_refresh_at: datetime | None) -> None:
        with self.lock:
            self._state["lastError"] = {"code": code, "message": message, "at": iso_utc(at)}
            self._state["nextRefreshAt"] = iso_utc(next_refresh_at)
            self._state["stale"] = True
            self._persist_state_locked()
        self.mark_catalog_stale()

    def set_next_refresh(self, next_refresh_at: datetime | None) -> None:
        with self.lock:
            self._state["nextRefreshAt"] = iso_utc(next_refresh_at)
            self._persist_state_locked()
