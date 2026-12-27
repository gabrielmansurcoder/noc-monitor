"""Testes do núcleo (sem interface gráfica).

Rodar da raiz do projeto:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from noc_monitor.config import ConfigError, load_hosts, load_settings
from noc_monitor.history import HistoryStore
from noc_monitor.models import Host, HostStatus, summarize
from noc_monitor.ping import (
    build_ping_command,
    parse_ping_output,
    subprocess_kwargs,
)
from noc_monitor.report import (
    build_pdf,
    build_report_html,
    cleanup_old_reports,
)
from noc_monitor.scanner import ScanAlreadyRunning, ScanCoordinator, ScanResult


def make_host(name="SRV01", ip="10.0.0.1", category="Servidores", host_id=1):
    return Host(host_id=host_id, name=name, ip=ip, category=category)


class HostStateTests(unittest.TestCase):
    def test_starts_unknown_not_online(self):
        host = make_host()
        self.assertIs(host.status, HostStatus.UNKNOWN)
        self.assertIsNone(summarize([host]).availability_pct)

    def test_single_failure_is_offline(self):
        # Regra do operador: não respondeu ao ping = Offline, direto.
        host = make_host()
        host.register_result(True, 5)
        host.register_result(False)
        self.assertIs(host.status, HostStatus.OFFLINE)

    def test_repeated_failures_count_one_drop(self):
        host = make_host()
        for _ in range(5):
            host.register_result(False)
        self.assertIs(host.status, HostStatus.OFFLINE)
        self.assertEqual(host.drops_today, 1)  # não conta de novo a cada falha

    def test_recovery_and_new_drop(self):
        host = make_host()
        for _ in range(3):
            host.register_result(False)
        host.register_result(True, 2)
        self.assertIs(host.status, HostStatus.ONLINE)
        self.assertIsNone(host.offline_since)
        for _ in range(3):
            host.register_result(False)
        self.assertEqual(host.drops_today, 2)

    def test_sub_ms_latency_is_online(self):
        host = make_host()
        host.register_result(True, 0.5)
        self.assertTrue(host.is_online)

    def test_drops_reset_on_new_day(self):
        host = make_host()
        day1 = datetime(2026, 12, 21, 8, 0)
        for _ in range(3):
            host.register_result(False, now=day1)
        self.assertEqual(host.drops_today, 1)
        host.register_result(True, 1, now=day1 + timedelta(days=1))
        self.assertEqual(host.drops_today, 0)


class PingParserTests(unittest.TestCase):
    def test_windows_portuguese(self):
        output = "Resposta de 10.0.0.1: bytes=32 tempo=12ms TTL=64"
        self.assertEqual(parse_ping_output(output, 0), 12)

    def test_windows_sub_ms(self):
        output = "Resposta de 10.0.0.1: bytes=32 tempo<1ms TTL=128"
        self.assertEqual(parse_ping_output(output, 0), 0.5)

    def test_english(self):
        output = "Reply from 10.0.0.1: bytes=32 time=3ms TTL=64"
        self.assertEqual(parse_ping_output(output, 0), 3)

    def test_unreachable_with_zero_exit_code_is_failure(self):
        output = "Resposta de 10.0.0.9: Host de destino inacessível."
        self.assertIsNone(parse_ping_output(output, 0))

    def test_timeout_is_failure(self):
        self.assertIsNone(parse_ping_output("Esgotado o tempo limite.", 1))

    def test_windows_ping_has_no_console_window(self):
        # Sem CREATE_NO_WINDOW, cada ping abre uma janela preta piscando.
        kwargs = subprocess_kwargs("Windows")
        self.assertEqual(kwargs.get("creationflags"), 0x08000000)
        self.assertEqual(subprocess_kwargs("Linux"), {})

    def test_command_is_argument_list_without_shell(self):
        command = build_ping_command("10.0.0.1", 1000, system="Windows")
        self.assertEqual(command, ["ping", "-n", "1", "-w", "1000", "10.0.0.1"])


class ConfigTests(unittest.TestCase):
    def write_config(self, data) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_original_format_loads_with_clean_category(self):
        path = self.write_config(
            {"1 - Servidores": [{"name": "SRV01", "ip": "10.0.0.1"}]}
        )
        categories, hosts, warnings = load_hosts(path)
        self.assertEqual(categories[0].name, "1 - Servidores")
        self.assertEqual(hosts[0].category, "1 - Servidores")
        self.assertEqual(warnings, [])

    def test_duplicate_ip_is_allowed_and_google_dns_warns(self):
        # IP repetido com dois nomes pode ser o mesmo servidor: sem aviso.
        # DNS do Google com IP errado continua avisando.
        path = self.write_config(
            {
                "Servidores": [
                    {"name": "A", "ip": "10.0.0.1"},
                    {"name": "B", "ip": "10.0.0.1"},
                    {"name": "DNS DO GOOGLE", "ip": "4.1.1.1"},
                ]
            }
        )
        _categories, hosts, warnings = load_hosts(path)
        self.assertEqual(len(hosts), 3)
        self.assertFalse(any("duplicado" in w for w in warnings))
        self.assertTrue(any("Google DNS" in w for w in warnings))

    def test_invalid_ip_is_clear_error(self):
        path = self.write_config(
            {"Servidores": [{"name": "A", "ip": "999.0.0.1; rm -rf"}]}
        )
        with self.assertRaises(ConfigError):
            load_hosts(path)

    def test_empty_and_malformed_configs_are_errors(self):
        with self.assertRaises(ConfigError):
            load_hosts(self.write_config({}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bad = Path(tmp.name) / "config.json"
        bad.write_text("{ nao-json", encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_hosts(bad)

    def test_settings_defaults_and_validation(self):
        path = self.write_config(
            {"Servidores": [{"name": "A", "ip": "10.0.0.1"}]}
        )
        settings, warnings = load_settings(path)
        self.assertEqual(settings.concurrency, 40)
        self.assertEqual(warnings, [])
        (path.parent / "settings.json").write_text(
            json.dumps({"concurrency": 9999, "schedule_time": "25:99",
                        "desconhecida": 1}),
            encoding="utf-8",
        )
        settings, warnings = load_settings(path)
        self.assertEqual(settings.concurrency, 128)  # limitado ao teto
        self.assertEqual(settings.schedule_time, "08:00")  # inválido -> padrão
        self.assertEqual(len(warnings), 2)


class ScannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_and_progress(self):
        hosts = [make_host(f"H{i}", f"10.0.0.{i}", host_id=i) for i in range(1, 21)]
        running = 0
        peak = 0

        async def fake_ping(host, timeout_ms):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.02)
            running -= 1
            return True, 5.0

        seen = []
        coordinator = ScanCoordinator(concurrency=5, ping_func=fake_ping)
        result = await coordinator.scan(
            hosts, "global", progress=lambda h, done, total: seen.append(done)
        )
        self.assertTrue(result.is_complete)
        self.assertEqual(result.completed, 20)
        self.assertLessEqual(peak, 5)
        self.assertGreater(peak, 1)  # realmente paralelo
        self.assertEqual(seen, list(range(1, 21)))
        self.assertTrue(all(h.is_online for h in hosts))

    async def test_cancel_stops_and_reports_partial(self):
        hosts = [make_host(f"H{i}", f"10.0.0.{i}", host_id=i) for i in range(1, 51)]

        async def slow_ping(host, timeout_ms):
            await asyncio.sleep(10)
            return True, 1.0

        coordinator = ScanCoordinator(concurrency=10, ping_func=slow_ping)
        task = asyncio.create_task(coordinator.scan(hosts, "global"))
        await asyncio.sleep(0.05)
        coordinator.cancel()
        result = await asyncio.wait_for(task, timeout=2)
        self.assertTrue(result.cancelled)
        self.assertFalse(result.is_complete)
        self.assertFalse(coordinator.is_scanning)

    async def test_second_scan_is_refused(self):
        hosts = [make_host()]

        async def slow_ping(host, timeout_ms):
            await asyncio.sleep(0.2)
            return True, 1.0

        coordinator = ScanCoordinator(ping_func=slow_ping)
        first = asyncio.create_task(coordinator.scan(hosts, "global"))
        await asyncio.sleep(0.02)
        with self.assertRaises(ScanAlreadyRunning):
            await coordinator.scan(hosts, "global")
        await first


class ReportAndHistoryTests(unittest.TestCase):
    def test_report_escapes_html_and_declares_partial(self):
        host = make_host(name="<script>alert(1)</script>")
        host.register_result(False)
        result = ScanResult(
            scope="global", total=10, completed=3, cancelled=True,
            started_at=datetime(2026, 12, 21, 8, 0),
            finished_at=datetime(2026, 12, 21, 8, 1),
        )
        html = build_report_html([host], result=result)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("parcial/cancelada", html)

    def test_build_pdf_creates_real_file(self):
        host = make_host()
        host.register_result(True, 5)
        with tempfile.TemporaryDirectory() as tmp:
            path = build_pdf(Path(tmp) / "relatorio.pdf", [host])
            data = path.read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertGreater(len(data), 1000)

    def test_history_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = HistoryStore(Path(tmp) / "history.db")
            host = make_host()
            for _ in range(3):
                host.register_result(False)
            result = ScanResult(
                scope="global", total=1, completed=1, cancelled=False,
                started_at=datetime.now(), finished_at=datetime.now(),
            )
            store.record_scan(result, summarize([host]))
            store.save_hosts([host])
            store.set_meta("last_scheduled_report", "2026-12-21")

            restored = make_host()
            store.load_into([restored])
            self.assertIs(restored.status, HostStatus.OFFLINE)
            self.assertEqual(restored.drops_today, 1)
            self.assertEqual(len(store.recent_global_scans()), 1)
            self.assertEqual(store.get_meta("last_scheduled_report"), "2026-12-21")
            store.close()

    def test_cleanup_only_removes_old_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            old = directory / "Relatorio_NOC_2020_01_01_080000.pdf"
            other = directory / "Relatorio_NOC_manual.pdf"
            old.write_bytes(b"x")
            other.write_bytes(b"x")
            old_time = datetime(2020, 1, 1).timestamp()
            import os
            os.utime(old, (old_time, old_time))
            os.utime(other, (old_time, old_time))
            removed = cleanup_old_reports(
                directory, 180, now=datetime(2026, 12, 21)
            )
            self.assertEqual(removed, 1)
            self.assertFalse(old.exists())
            self.assertTrue(other.exists())  # fora do padrão: nunca tocado




class UiWiringTests(unittest.TestCase):
    """Protege contra sinal conectado mas não declarado (erro da v2.0.2).

    Não importa Qt: lê o código-fonte e confere que todo sinal próprio
    conectado na janela principal existe na classe que o emite.
    """

    def test_dashboard_signals_exist(self):
        import ast

        root = Path(__file__).resolve().parents[1]
        dashboard_src = (root / "noc_monitor/ui/dashboard.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(dashboard_src)
        declared = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "DashboardPage":
                for item in node.body:
                    if isinstance(item, ast.Assign) and isinstance(
                        item.value, ast.Call
                    ):
                        func = item.value.func
                        if isinstance(func, ast.Name) and func.id == "Signal":
                            declared.add(item.targets[0].id)
        main_src = (root / "noc_monitor/ui/main_window.py").read_text(
            encoding="utf-8"
        )
        import re

        connected = set(
            re.findall(r"self\.dashboard\.(\w+)\.connect", main_src)
        )
        self.assertTrue(connected, "nenhuma conexão encontrada")
        self.assertEqual(connected - declared, set())

    def test_failed_scheduled_pdf_is_not_marked_done(self):
        # Regressão: o relatório automático que falhava era marcado como
        # feito no dia e sumia em silêncio. Só marca com PDF gerado.
        root = Path(__file__).resolve().parents[1]
        main_src = (root / "noc_monitor/ui/main_window.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("path = self.export_pdf(silent=True", main_src)
        self.assertIn("if path is not None:", main_src)
        self.assertIn("_scheduled_report_failed_on", main_src)


if __name__ == "__main__":
    unittest.main()
