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
        spec = settings.Experiment()
        signature = {"channels": spec.channels, "experiment": spec.model_dump(mode="json")}
        batch = (np.zeros((3, spec.channels, SIZE, SIZE), np.float32), np.ones((3, 7, SIZE, SIZE), np.float32),
                 np.ones((3, 7, SIZE, SIZE), np.float32), np.arange(3), np.ones(3))
        loader = SimpleNamespace(stream=lambda *args: [batch])
        catalogs = {key: {"train": [], "valid": []} for key in settings.KEYS}
        args = SimpleNamespace(epochs=1, steps=1, eval_steps=1, batch=3)
        units = dict(zip(settings.KEYS, ("degrees_C", "1e-3")))
        for target in (1, 2):
            args.epochs = target
            train.run(args, torch.device("cpu"), catalogs, signature, units, Monitor(work), loader)
            self.assertEqual(resume(output)["epoch"], target)
        self.assertTrue((work / "metrics.jsonl").exists())
        self.assertFalse(list(output.glob("*.json*")))

    def test_catalog_rejects_empty_layers_and_inconsistent_utc(self):
        from types import SimpleNamespace

        day = date(2026, 1, 1)
        splits = {"train": (day, date(2026, 1, 2))}
        path = Path(__file__)
        grid = SimpleNamespace(times=["2026-01-01T00:00:00Z"], shape=(4, 5), version="v", variable="so",
                               direct=True, depths=DEPTHS, units="1e-3")
        other = SimpleNamespace(**vars(grid))
        other.times = ["2026-01-02T12:00:00Z"]
        with (patch.object(samples, "SPLITS", splits), patch.object(samples, "source", return_value=path),
              patch.object(service, "source_version", return_value="v"),
              patch.object(samples, "inspect_day", side_effect=[(g, (0, 1, 2)) for g in (grid, other, grid)]),
              patch.object(service, "wet_layer", side_effect=[True, True, True, True, False])):
            with self.assertRaisesRegex(ValueError, "12:00:00Z"):
                samples.catalog("global-salinity")
            with self.assertRaisesRegex(ValueError, "empty depth"):
                samples.catalog("global-salinity")

    def test_split_and_revision_guard_and_zero_baseline(self):
        from trainer.src.assess import summary

        with self.assertRaisesRegex(ValueError, "dates changed"):
            samples.verify_data({"splits": {}}, {})
        key = settings.KEYS[0]
        with patch.object(samples, "catalog", return_value=({}, "new", "degrees_C")):
            with self.assertRaisesRegex(ValueError, "data or units changed"):
                samples.verify_data({"splits": samples.split_dates(), key: "old"}, {})
        scores = np.ones((3, 7, 12))
        scores[:, :, 2] = 0
        row = summary(scores, [1], 1)
        self.assertIsNone(row["gain"])
        self.assertEqual(row["n_d"][0], [1] * 7)
        self.assertEqual(row["mae_d"][0], [1.] * 7)

    def test_catalog_identity_uses_contents_instead_of_file_identity(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        day = date(2026, 1, 1)
        path = folder / "file_2026_01_01.nc"
        grid = SimpleNamespace(times=["2026-01-01T00:00:00Z"], shape=(4, 5), variable="so",
                               direct=True, depths=DEPTHS, units="1e-3")
        with (patch.object(samples, "SPLITS", {"train": (day, day)}),
              patch.object(samples, "source", return_value=path),
              patch.object(samples, "inspect_day", return_value=(grid, (0, 1, 2))),
              patch.object(service, "wet_layer", return_value=True)):
            identities = []
            for content in (b"same", b"same", b"edit"):
                path.write_bytes(content)
                grid.version = service.source_version(path)
                identities.append(samples.catalog("global-salinity")[1])
            self.assertEqual(identities[0], identities[1])
            self.assertNotEqual(identities[1], identities[2])
