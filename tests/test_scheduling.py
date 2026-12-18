"""Deterministic host-load and per-dataset scheduling checks."""
import unittest
from unittest.mock import patch

from server.config import ForecastSettings
from server.forecasting.load import LoadMonitor
from server.forecasting.models import MODELS
from server.forecasting.service import ForecastService
from server.workers import model_lookback


MODEL_ID = next(iter(MODELS))


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.settings = ForecastSettings(enabled=True, idle_seconds=10, horizon_days=7, algorithms={},
                                         models={"global-salinity": [MODEL_ID], "global-temperature": []})
        self.load = LoadMonitor(self.settings)
        self.sample = self.enterContext(patch("server.forecasting.load.host_sample"))
        self.clock = self.enterContext(patch("server.forecasting.load.monotonic"))
        self.sleep = self.enterContext(patch("server.forecasting.load.sleep"))

    def test_cpu_saturation_slows_but_never_starves(self):
        for i in range(30):
            self.clock.return_value = i * 3
            self.sample.return_value = 0, 100 * i, 800
            self.assertTrue(self.load.permit(False))
        self.assertEqual(self.load.cpu, 100)
        self.assertEqual(self.load.mode, "paced")
        self.assertEqual(self.sleep.call_count, 29)
        self.clock.return_value = 90
        self.sample.return_value = 90, 3000, 800
        self.assertTrue(self.load.permit(False))
        self.assertEqual(self.load.mode, "normal")

    def test_low_memory_recovery_and_unavailable_counters(self):
        self.clock.return_value = 0
        self.sample.return_value = 0, 100, 200
        self.assertFalse(self.load.permit(False))
        self.clock.return_value = 5
        self.sample.return_value = 50, 200, 600
        self.assertTrue(self.load.permit(False))
        self.assertEqual(self.load.mode, "paced")
        self.clock.return_value = 10
        self.sample.side_effect = OSError
        self.assertTrue(self.load.permit(False))
        self.assertEqual(self.load.mode, "counters_unavailable")

    def test_network_transfer_paces_even_when_cpu_is_idle(self):
        self.clock.return_value = 0
        self.sample.return_value = 0, 100, 1024
        self.assertTrue(self.load.permit(True))
        self.assertEqual(self.load.mode, "paced")
        self.assertTrue(self.load.permit(False))
        self.assertEqual(self.load.mode, "normal")

    def test_history_only_extended_for_enabled_and_permitted_models(self):
        self.assertEqual(model_lookback(self.settings), {"global-salinity": 6, "global-temperature": 6})
        self.settings.allowed_sources = ["local"]
        self.assertEqual(model_lookback(self.settings), {})
        self.settings.allowed_sources = ["copernicus"]
        self.settings.backfill_model_history = False
        self.assertEqual(model_lookback(self.settings), {})
        self.settings.backfill_model_history = True
        self.settings.enabled = False
        self.assertEqual(model_lookback(self.settings), {})

    def test_joint_model_waits_for_both_syncs_but_algorithm_can_run(self):
        self.settings.models["global-temperature"] = [MODEL_ID]
        self.settings.algorithms["global-temperature"] = ["damped_trend"]
        pending = {"global-salinity"}
        job = ForecastService(self.settings, awaiting_source=pending.__contains__)
        with patch.object(job, "_advance", return_value=True) as advance:
            job.run_once(lambda: True)
            self.assertEqual(advance.call_args.args[0], "global-temperature")
            self.assertEqual(advance.call_args.args[2], "algorithm")
            job.run_once(lambda: True)
            self.assertEqual(advance.call_args.args[2], "algorithm")
            pending.clear()
            job.run_once(lambda: True)
            self.assertEqual(advance.call_args.args[0], "global-salinity")
