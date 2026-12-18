"""Training and download checks using small offline grids."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import h5py
import numpy as np
import torch
import xarray as xr

from server.datasets import service
from server.forecasting.models.features import DEPTHS, SIZE
from trainer.src import auxiliary, checkpoints, download, samples, settings, train


class JointInputTests(unittest.TestCase):
    def test_only_joint_inputs_are_supported(self):
        with self.assertRaises(ValueError):
            settings.Experiment(joint=False)
        with self.assertRaises(ValueError):
            settings.Experiment(initialize_v1=True)
        with self.assertRaises(ValueError):
            train.ResidualUNet(20)

    def test_reject_unregistered_checkpoint_format(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        torch.save({"format": "resunet20-7-v1", "epoch": 1}, checkpoints.slot(root, 1))
        with self.assertRaisesRegex(ValueError, "Invalid checkpoint"):
            checkpoints.resume(root)

    def setUp(self):
        self.day = date(2024, 12, 1)

    def test_download_and_roundtrip(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "work/download").mkdir(parents=True)
        self.enterContext(patch.object(download, "ROOT", root))
        self.enterContext(patch.object(auxiliary, "SOURCE", root / "datasets"))
        self.enterContext(patch.object(service, "GLOBAL_LAT", service.GLOBAL_LAT[:5]))
        self.enterContext(patch.object(service, "GLOBAL_LON", service.GLOBAL_LON[:6]))
        for key in settings.AUXILIARY:
            coords = {"time": [np.datetime64(self.day), np.datetime64(self.day + timedelta(days=1))],
                      "latitude": service.GLOBAL_LAT[::-1], "longitude": service.GLOBAL_LON}
            if key != "zos":
                coords["depth"] = [DEPTHS[0], 5., *DEPTHS[1:]]
            shape = tuple(map(len, coords.values()))
            data = np.arange(np.prod(shape), dtype=np.float32).reshape(shape)
            data[:, 0, 0] = np.nan
            field = xr.DataArray(data, coords=coords, dims=list(coords), name=key)
            field.attrs["units"] = "m" if key == "zos" else "m s-1"
            remote = auxiliary.validate(field.to_dataset(), key)
            selected = download.select_day(remote, key, self.day)
            download.publish(key, self.day, selected, 100, 1)
            self.assertFalse(download.missing(key, self.day))
            self.assertIsNone(download.select_day(remote, key, self.day))
            with h5py.File(samples.source(key, self.day)) as f:
                self.assertEqual(f[key].compression, "gzip")
                self.assertTrue(f[key].shuffle)
                self.assertEqual(f[key].shape, (1, 1 if key == "zos" else 3, 5, 6))
                np.testing.assert_equal(f[key][:], selected.values)
                np.testing.assert_allclose(f["depth"][:], auxiliary.levels(key))
            field.attrs["units"] = "wrong"
            with self.assertRaises(ValueError):
                auxiliary.validate(field.to_dataset(), key)

    def test_join_requires_matching_dates_and_times(self):
        a, b = settings.KEYS
        rows = {k: {"train": [(Path(k), (0, 1, 2), self.day)]} for k in (a, b)}
        spec = settings.Experiment(joint=True)
        sig = {"experiment": spec.model_dump(mode="json"), a: {"utc": "00"}, b: {"utc": "12"}}
        with self.assertRaisesRegex(ValueError, "UTC"):
            samples.attach_inputs(rows, sig, {})
        sig[b]["utc"] = "00"
        rows[b]["train"][0] = (Path(b), (0, 1, 2), self.day + timedelta(days=1))
        with self.assertRaisesRegex(ValueError, "Misaligned"):
            samples.attach_inputs(rows, sig, {})

    def test_no_future_covariates_and_independent_masks(self):
        spec = settings.Experiment(joint=True, auxiliary=("uo", "vo", "zos"))
        self.assertEqual(spec.channels, 76)
        self.assertEqual(settings.Experiment(joint=True).channels, 34)
        rows, scales = {}, {}
        for i, k in enumerate(("global-salinity", *spec.auxiliary)):
            levels = (0,) if k == "zos" else (0, 1, 2)
            field = np.full((1, len(levels), SIZE, SIZE), i+1., dtype=np.float32)
            field[0, -1, 0, i] = np.nan
            rows[k] = [(field, levels)] * 7
            scales[k] = [(0., 1.)] * len(levels)
        result = samples.augment(np.zeros((20, SIZE, SIZE), np.float32), rows, scales, 2, 0, 0)
        self.assertEqual(result.shape, (76, SIZE, SIZE))
        for i in range(4):
            self.assertEqual(result[20+i*14, 1, 1], i+1)
            self.assertEqual(result[20+i*14, 0, i], 0)
            self.assertEqual(result[27+i*14, 0, i], 0)
            self.assertEqual(result[27+i*14, 1, 1], 1)
        seq = [(None, None, None, {"zos": (i, (0,))}) for i in range(14)]
        from contextlib import ExitStack
        with ExitStack() as stack, patch.object(samples.h5py, "File") as opened:
            samples.history_inputs(stack, seq)
            self.assertEqual([c.args[0] for c in opened.call_args_list], list(range(7)))

    def test_gradient_ignores_land_and_is_differentiable(self):
        w = torch.ones(1, 7, 4, 4)
        w[..., -1] = 0
        err = torch.zeros_like(w)
        err[..., -1] = 50
        self.assertEqual(train.gradient_error(err, w).sum().item(), 0)
        err[..., 1] = 1
        loss = train.gradient_error(err.requires_grad_(), w).sum()
        self.assertGreater(loss.item(), 0)
        loss.backward()
        self.assertTrue(torch.isfinite(err.grad).all())
        self.assertFalse(err.grad[..., -1].any())

    def test_change_metrics(self):
        target = torch.arange(4.).view(1, 1, 2, 2)
        for pred, expected in [(target, 1.), (-target, -1.), (target*0, None)]:
            terms = train.score_terms(pred, target, torch.ones_like(target))
            values = train.spatial_metrics(terms.numpy())
            self.assertEqual(values["change_correlation"], [[expected]])
            if expected == 1.:
                self.assertEqual(values["gradient_mae"], [[0.]])
