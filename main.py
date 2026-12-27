#!/usr/bin/env python3
"""Ponto de entrada do NOC Monitor v2.

Uso:
    python main.py                     # abre o programa
    python main.py --config CAMINHO    # usa outro config.json
    python main.py --no-boot-scan      # não varre ao abrir
    python tools/check_config.py       # só valida o config, sem abrir a tela
"""
from __future__ import annotations

import argparse
import asyncio
import os

os.environ.setdefault("QT_API", "pyside6")
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Permite rodar tanto da pasta do projeto quanto de outro diretório.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from noc_monitor.config import (  # noqa: E402
    ConfigError,
    app_data_dir,
    find_config,
    load_hosts,
    load_settings,
)
from noc_monitor.history import HistoryStore  # noqa: E402

log = logging.getLogger("noc_monitor")


def setup_logging() -> Path:
    log_path = app_data_dir() / "app.log"
    handler = RotatingFileHandler(
        log_path, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None:
        root.addHandler(logging.StreamHandler(sys.stderr))
    return log_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NOC Monitor — Scan de Rede")
    parser.add_argument("--config", help="Caminho do config.json")
    parser.add_argument(
        "--no-boot-scan", action="store_true",
        help="Não executar a varredura inicial ao abrir",
    )
    args = parser.parse_args(argv)

    log_path = setup_logging()
    log.info("Iniciando NOC Monitor (log em %s)", log_path)

    # Import tardio: --help e erros de config não dependem da tela abrir.
    from PySide6.QtCore import QLockFile
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox
    import qasync

    # Sem AppUserModelID proprio, o Windows agrupa a janela sob a
    # identidade do python.exe e a barra de tarefas mostra o icone do
    # Python, nao o do programa. Com ID proprio + icone da janela,
    # a barra de tarefas usa o icone do NOC Monitor.
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "NOCMonitor.App"
            )
        except Exception:
            pass

    app = QApplication(sys.argv[:1])
    app.setApplicationName("NOC Monitor")
    app.setOrganizationName("NOC Monitor")
    app_icon = None
    for candidate in (
        Path(__file__).resolve().parent / "assets" / "icon.ico",
        Path(__file__).resolve().parent / "assets" / "icon.png",
        Path(getattr(sys, "_MEIPASS", "")) / "assets" / "icon.ico",
        Path(getattr(sys, "_MEIPASS", "")) / "assets" / "icon.png",
    ):
        if candidate.is_file():
            app_icon = QIcon(str(candidate))
            app.setWindowIcon(app_icon)
            break

    # Instância única: duas cópias varrendo/gerando relatório ao mesmo tempo
    # era uma fonte de conflito na versão anterior.
    lock = QLockFile(str(app_data_dir() / "noc_monitor.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(
            None,
            "NOC Monitor",
            "O NOC Monitor já está aberto nesta máquina.",
        )
        return 2

    try:
        config_path = find_config(args.config)
        settings, settings_warnings = load_settings(config_path)
        categories, hosts, config_warnings = load_hosts(config_path)
    except ConfigError as exc:
        log.error("Configuração inválida: %s", exc)
        QMessageBox.critical(None, "Configuração", str(exc))
        return 2

    warnings = settings_warnings + config_warnings
    for warning in warnings:
        log.warning("Config: %s", warning)
    log.info(
        "Config carregado de %s: %d categorias, %d hosts, %d aviso(s)",
        config_path, len(categories), len(hosts), len(warnings),
    )

    history = HistoryStore(app_data_dir() / "history.db")
    history.load_into(hosts)

    from noc_monitor.ui.main_window import NOCMainWindow

    window = NOCMainWindow(
        categories=categories,
        hosts=hosts,
        settings=settings,
        warnings=warnings,
        history=history,
        boot_scan=not args.no_boot_scan,
    )

    def excepthook(exc_type, exc, tb) -> None:
        log.critical("Erro não tratado", exc_info=(exc_type, exc, tb))
        QMessageBox.critical(
            window,
            "Erro inesperado",
            f"Ocorreu um erro inesperado:\n{exc}\n\n"
            f"Detalhes gravados em:\n{log_path}",
        )

    sys.excepthook = excepthook
    if app_icon is not None:
        window.setWindowIcon(app_icon)

    window.show()
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    # A varredura inicial só começa com o loop rodando e a janela visível.
    loop.call_soon(window.start_boot_routine)
    try:
        with loop:
            return loop.run_forever()
    finally:
        history.close()
        lock.unlock()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # sem console (pythonw), erro precisa aparecer
        try:
            log_path = setup_logging()
            log.critical("Falha ao iniciar", exc_info=exc)
        except Exception:
            log_path = app_data_dir() / "app.log"
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    None,
                    f"O NOC Monitor não conseguiu abrir:\n{exc}\n\n"
                    f"Detalhes em:\n{log_path}",
                    "NOC Monitor",
                    0x10,
                )
            except Exception:
                pass
        raise SystemExit(1)
