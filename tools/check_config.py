#!/usr/bin/env python3
"""Valida o config.json sem abrir a interface.

Uso:  python tools/check_config.py [caminho-do-config.json]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from noc_monitor.config import ConfigError, find_config, load_hosts, load_settings


def main() -> int:
    try:
        config_path = find_config(sys.argv[1] if len(sys.argv) > 1 else None)
        settings, settings_warnings = load_settings(config_path)
        categories, hosts, warnings = load_hosts(config_path)
    except ConfigError as exc:
        print(f"ERRO: {exc}")
        return 2

    print(f"Config: {config_path}")
    for category in categories:
        print(f"  {category.name}: {category.total} host(s)")
    print(f"Total: {len(hosts)} hosts em {len(categories)} categorias")
    print(
        f"Varredura: {settings.concurrency} pings simultâneos, "
        f"timeout {settings.ping_timeout_ms} ms. "
        "Respondeu = Online, não respondeu = Offline."
    )
    all_warnings = settings_warnings + warnings
    if all_warnings:
        print(f"\n{len(all_warnings)} aviso(s) — confira, mas o programa abre:")
        for warning in all_warnings:
            print(f"  - {warning}")
    else:
        print("\nNenhum aviso. Config limpo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
