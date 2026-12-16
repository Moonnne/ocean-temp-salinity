"""Exercise isolated CPU training, release selection and source/feature parity."""
from datetime import date
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import torch

from server.datasets import service
from server.forecasting.models.zlb.features import DEPTHS, SIZE, encode
from trainer.src import cli, samples, settings, train
from trainer.src.checkpoints import resume
from trainer.src.live_tuning import Monitor


class TrainerTests(unittest.TestCase):
    def test_template_initialization_preserves_local_changes(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(settings.ROOT, Path(__file__).resolve().parents[1])
        cli.initialize_config(folder)
        for name in ("config", "control"):
            expected = settings.ROOT / "src" / f"{name}.example.yaml"
            self.assertEqual((folder / f"{name}.yaml").read_bytes(), expected.read_bytes())
        (folder / "config.yaml").write_bytes(b"run: local\n")
        cli.initialize_config(folder)
        self.assertEqual((folder / "config.yaml").read_bytes(), b"run: local\n")

    def test_isolation_and_date_windows(self):
        path = samples.source(settings.KEYS[0], date(2026, 1, 1))
        self.assertTrue(path.is_relative_to(settings.ROOT / "datasets"))
        for folder in (path, settings.OUT, settings.WORK):
            self.assertFalse(folder.is_relative_to(service.DATA))
        cfg = settings.CONFIG.model_dump()
        cfg["splits"]["valid"] = cfg["splits"]["train"]
        with self.assertRaises(ValueError):
            settings.Settings.model_validate(cfg)
        cfg["splits"] = settings.SPLITS
        cfg["run"] = "../data"
        with self.assertRaises(ValueError):
            settings.Settings.model_validate(cfg)

    def test_shared_features_wrap_at_dateline(self):
        values = np.ones((14, SIZE, SIZE), np.float32)
        values[:, 0, 10] = np.nan
        values[8:] += 2
        day = date(2026, 2, 2)
        stats = [(0, 2)] * 3
        x, y, w, _, _ = samples.features(values, day, 1, 0, 4310, stats)
        expected = encode(values[:7], day, DEPTHS[1], service.GLOBAL_LAT[:SIZE],
                          service.GLOBAL_LON[(4310 + np.arange(SIZE)) % 4320], stats[1])
        np.testing.assert_equal(x, expected)
        self.assertFalse(w[:, 0, 10].any())
        self.assertEqual(y[-1, 1, 1], 1)

    def test_one_step_cpu_and_resume(self):
        torch.set_num_threads(2)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        output, work = folder / "output", folder / "work"
        output.mkdir()
        work.mkdir()
        self.enterContext(patch.object(train, "OUT", output))
        self.enterContext(patch("trainer.src.live_tuning.CONTROL", settings.TEMPLATES / "control.example.yaml"))
        self.enterContext(patch.object(train, "normalization", return_value=[(0., 1.)] * 3))
        batch = (np.zeros((3, 20, SIZE, SIZE), np.float32), np.ones((3, 7, SIZE, SIZE), np.float32),
                 np.ones((3, 7, SIZE, SIZE), np.float32), np.arange(3), np.ones(3))
        loader = SimpleNamespace(stream=lambda *args: [batch])
        catalogs = {key: {"train": [], "valid": []} for key in settings.KEYS}
        args = SimpleNamespace(epochs=1, steps=1, eval_steps=1, batch=3)
        units = dict(zip(settings.KEYS, ("degrees_C", "1e-3")))
        for target in (1, 2):
            args.epochs = target
            train.run(args, torch.device("cpu"), catalogs, {}, units, Monitor(work), loader)
            self.assertEqual(resume(output)["epoch"], target)
        self.assertTrue((work / "metrics.jsonl").exists())
        self.assertFalse(list(output.glob("*.json*")))
