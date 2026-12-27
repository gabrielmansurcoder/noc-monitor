"""Carga e validação de config.json e settings.json.

O formato do config.json é exatamente o original:
    {"Categoria": [{"name": "...", "ip": "10.0.0.1"}, ...], ...}
Nenhuma mudança nele é necessária.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .models import Category, Host


class ConfigError(Exception):
    """Erro de configuração com mensagem pronta para mostrar ao operador."""


@dataclass
class Settings:
    concurrency: int = 40
    ping_timeout_ms: int = 1000
    boot_scan: bool = True
    schedule_enabled: bool = True
    schedule_time: str = "08:00"
    export_dir: str = ""  # vazio = Documentos/NOC-EXPORTS
    report_retention_days: int = 180  # 0 = nunca apagar
    topology_map: dict[str, str] = field(default_factory=dict)
    category_weights: dict[str, float] = field(default_factory=dict)


def app_root() -> Path:
    """Pasta do executável (PyInstaller) ou raiz do projeto (código-fonte)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def app_data_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    path = base / "NOC Monitor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_export_dir() -> Path:
    return Path.home() / "Documents" / "NOC-EXPORTS"


def find_config(explicit: Optional[str] = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_path = os.environ.get("NOC_CONFIG")
    if env_path:
        candidates.append(Path(env_path).expanduser())
    candidates.append(app_root() / "config.json")
    candidates.append(Path.cwd() / "config.json")

    seen: set[Path] = set()
    searched: list[str] = []
    for candidate in candidates:
        resolved = candidate.resolve() if not candidate.is_absolute() else candidate
        if resolved in seen:
            continue
        seen.add(resolved)
        searched.append(str(resolved))
        if resolved.is_file():
            return resolved
    raise ConfigError(
        "Arquivo config.json não encontrado.\n\nLocais procurados:\n- "
        + "\n- ".join(searched)
        + "\n\nColoque o config.json ao lado do programa ou informe o caminho "
        "com:  NOC_Monitor.exe --config C:\\caminho\\config.json"
    )


def _validate_settings(raw: dict[str, Any], warnings: list[str]) -> Settings:
    settings = Settings()
    known = set(Settings.__dataclass_fields__)
    for key in raw:
        if key not in known:
            warnings.append(f"settings.json: opção desconhecida ignorada: {key!r}")

    def bounded_int(key: str, minimum: int, maximum: int) -> None:
        if key not in raw:
            return
        try:
            value = int(raw[key])
        except (TypeError, ValueError):
            warnings.append(f"settings.json: {key} inválido, usando o padrão.")
            return
        setattr(settings, key, max(minimum, min(maximum, value)))

    bounded_int("concurrency", 1, 128)
    bounded_int("ping_timeout_ms", 200, 10000)
    bounded_int("report_retention_days", 0, 3650)

    for key in ("boot_scan", "schedule_enabled"):
        if key in raw:
            if isinstance(raw[key], bool):
                setattr(settings, key, raw[key])
            else:
                warnings.append(f"settings.json: {key} deve ser true/false.")

    if "schedule_time" in raw:
        value = str(raw["schedule_time"]).strip()
        if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            settings.schedule_time = value
        else:
            warnings.append("settings.json: schedule_time deve ser HH:MM (24h).")

    if "export_dir" in raw:
        settings.export_dir = str(raw["export_dir"] or "").strip()

    if isinstance(raw.get("topology_map"), dict):
        settings.topology_map = {
            str(k): str(v) for k, v in raw["topology_map"].items() if str(v).strip()
        }
    elif "topology_map" in raw:
        warnings.append("settings.json: topology_map deve ser um objeto.")

    if isinstance(raw.get("category_weights"), dict):
        for key, value in raw["category_weights"].items():
            try:
                weight = float(value)
            except (TypeError, ValueError):
                warnings.append(f"settings.json: peso inválido para {key!r}.")
                continue
            if weight > 0:
                settings.category_weights[str(key)] = weight
    elif "category_weights" in raw:
        warnings.append("settings.json: category_weights deve ser um objeto.")

    return settings


def load_settings(config_path: Path) -> tuple[Settings, list[str]]:
    """settings.json é opcional e fica ao lado do config.json."""
    warnings: list[str] = []
    settings_path = config_path.parent / "settings.json"
    if not settings_path.is_file():
        return Settings(), warnings
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Não foi possível ler {settings_path}:\n{exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{settings_path} deve conter um objeto JSON {{...}}.")
    return _validate_settings(raw, warnings), warnings


def load_hosts(config_path: Path) -> tuple[list[Category], list[Host], list[str]]:
    """Valida o config inteiro antes de abrir a interface.

    Erros estruturais impedem a abertura com mensagem clara. Duplicidades e
    suspeitas viram avisos: o programa abre, mas o operador fica sabendo.
    """
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Não foi possível ler {config_path}:\n{exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"O arquivo {config_path} não é um JSON válido.\n"
            f"Linha {exc.lineno}, coluna {exc.colno}: {exc.msg}"
        ) from exc

    if not isinstance(raw, dict) or not raw:
        raise ConfigError(
            "config.json deve ser um objeto com categorias, por exemplo:\n"
            '{"1 - Servidores": [{"name": "SRV01", "ip": "10.0.0.1"}]}'
        )

    errors: list[str] = []
    warnings: list[str] = []
    categories: list[Category] = []
    hosts: list[Host] = []
    next_id = 1

    for category_name, entries in raw.items():
        category_name = str(category_name).strip()
        if not category_name:
            errors.append("Há uma categoria com nome vazio.")
            continue
        if not isinstance(entries, list):
            errors.append(f"Categoria {category_name!r}: o valor deve ser uma lista.")
            continue
        if not entries:
            warnings.append(f"Categoria {category_name!r} está vazia.")
            categories.append(Category(category_name))
            continue

        category = Category(category_name)
        for position, entry in enumerate(entries, start=1):
            where = f"{category_name!r}, item {position}"
            if not isinstance(entry, dict):
                errors.append(f"{where}: deve ser um objeto com name e ip.")
                continue
            name = str(entry.get("name", "")).strip()
            ip = str(entry.get("ip", "")).strip()
            if not name:
                errors.append(f"{where}: campo 'name' vazio.")
                continue
            try:
                ip = str(ipaddress.ip_address(ip))
            except ValueError:
                errors.append(f"{where} ({name}): IP inválido: {ip!r}.")
                continue
            host = Host(host_id=next_id, name=name, ip=ip, category=category_name)
            next_id += 1
            category.hosts.append(host)
            hosts.append(host)
        categories.append(category)

    if errors:
        raise ConfigError(
            "Problemas no config.json:\n\n- " + "\n- ".join(errors[:30])
            + (f"\n... e mais {len(errors) - 30}." if len(errors) > 30 else "")
        )
    if not hosts:
        raise ConfigError("config.json não contém nenhum host válido.")

    warnings.extend(_duplicate_warnings(hosts))
    return categories, hosts, warnings


def _duplicate_warnings(hosts: list[Host]) -> list[str]:
    warnings: list[str] = []

    # IP repetido com nomes diferentes NÃO é aviso: pode ser o mesmo
    # servidor respondendo por dois nomes, decisão do operador.
    name_counts = Counter(host.name.casefold() for host in hosts)
    repeated = [name for name, count in name_counts.items() if count > 1]
    if repeated:
        examples = []
        for folded in sorted(repeated)[:8]:
            group = [h for h in hosts if h.name.casefold() == folded]
            examples.append(
                f"{group[0].name} ({len(group)}x em "
                + ", ".join(sorted({h.category for h in group}))
                + ")"
            )
        warnings.append(
            "Nomes repetidos em categorias diferentes: " + "; ".join(examples)
            + ". Confira se não é erro de digitação."
        )

    google_dns = {"8.8.8.8", "8.8.4.4"}
    for host in hosts:
        folded = host.name.casefold()
        if ("dns" in folded and "google" in folded) and host.ip not in google_dns:
            warnings.append(
                f"{host.name!r} está com o IP {host.ip}, que não é um endereço "
                "público conhecido do Google DNS (8.8.8.8 / 8.8.4.4). Confira."
            )
    return warnings


def resolve_export_dir(settings: Settings) -> Path:
    if settings.export_dir:
        return Path(os.path.expandvars(settings.export_dir)).expanduser()
    return default_export_dir()


def resolve_topology(settings: Settings, category: str) -> Optional[Path]:
    raw = settings.topology_map.get(category, "").strip()
    if not raw:
        return None
    return Path(os.path.expandvars(raw)).expanduser()
