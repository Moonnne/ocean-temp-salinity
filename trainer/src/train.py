"""Standalone two-model trainer. Run via train.cmd. Never imported by FastAPI."""
import argparse
import os
import time

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

from server.forecasting.models.zlb.features import DEPTHS, SIZE
from .settings import ROOT, CONFIG, KEYS, OUT, WORK, device_name
from .checkpoints import FORMAT, resume, save, slot
from .runtime import exclusive
from .samples import PatchLoader, attach_inputs, catalog, check_versions, normalization, split_dates
from .network import ResidualUNet
from .live_tuning import Monitor


def tensors(batch, device):
    data = [torch.from_numpy(a).to(device, non_blocking=True) for a in batch[:3]]
    if device.type == "cuda":
        data[0] = data[0].contiguous(memory_format=torch.channels_last)
    return data


def pieces(batch, micro):
    for start in range(0, len(batch[0]), micro):
        yield tuple(a[start:start+micro] for a in batch)


def gradient_error(error, w):
    """Area-weighted gradient mismatch. No edge spans land or a missing cell."""
    dy = torch.diff(error, dim=-2)
    dx = torch.diff(error, dim=-1)
    wy = torch.minimum(w[:, :, :-1], w[:, :, 1:])
    wx = torch.minimum(w[..., :-1], w[..., 1:])
    # East-west spacing scales with cos(latitude). Cap the polar amplification.
    return (wy * dy.abs()).sum((-2, -1)) + (wx * dx.abs() / wx.clamp_min(.1)).sum((-2, -1))


def score_terms(pred, target, w):
    """Physical increments and area-weighted sums per sample and lead."""
    err = pred - target
    terms = (w, w*err**2, w*target**2, w*err.abs(), w*err, w*target.abs(), (w > 0).float(),
             w*pred, w*target, w*pred**2, w*pred*target)
    return torch.stack([*(a.sum((-2, -1)) for a in terms), gradient_error(err, w)], dim=-1)


def spatial_metrics(scores):
    n, _, tt, _, _, _, _, p, t, pp, pt, grad = scores.transpose(2, 0, 1)
    denom = np.sqrt(np.maximum(0, pp-p*p/n) * np.maximum(0, tt-t*t/n))
    corr = np.divide(pt-p*t/n, denom, out=np.zeros_like(n), where=denom > 0)
    return dict(gradient_mae=(grad/n).tolist(),
                change_correlation=np.where(denom > 0, np.clip(corr, -1, 1), None).tolist())


def backward(model, scaler, batch, device, micro, beta, gradient_weight=0):
    # Divide by the full valid area, so splitting the batch does not
    # give mostly-land patches more influence.
    denom = float(batch[2].sum(dtype=np.float64))
    if not denom:
        raise ValueError("No valid cells")
    total = torch.zeros((), device=device)
    for part in pieces(batch, micro):
        x, y, w = tensors(part, device)
        with torch.autocast(device.type, enabled=scaler.is_enabled()):
            pred = model(x)
        err = F.smooth_l1_loss(pred.float(), y, beta=beta, reduction="none")
        loss = (w * err).sum() / denom
        if gradient_weight:
            loss = loss + gradient_weight * gradient_error(pred.float() - y, w).sum() / denom
        scaler.scale(loss).backward()
        total += loss.detach()
    value = total.item()
    if not np.isfinite(value):
        raise FloatingPointError("Nonfinite loss. Resume from the previous checkpoint.")
    return value


def train_epoch(model, optimizer, scaler, stream, device, monitor, key, epoch, steps, gradient_weight=0):
    model.train()
    total = elapsed_wait = 0.0
    started = last = time.monotonic()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    for step, batch in enumerate(stream, 1):
        elapsed_wait += time.monotonic() - last
        options = monitor.check(key, epoch, step)
        lr = options.temperature_lr if key == KEYS[0] else options.salinity_lr
        for group in optimizer.param_groups:
            group.update(lr=lr, weight_decay=options.weight_decay)
        micro = min(options.micro_batch or len(batch[0]), monitor.micro_limit)
        while True:
            optimizer.zero_grad(set_to_none=True)
            try:
                loss = backward(model, scaler, batch, device, micro, options.huber_beta, gradient_weight)
                break
            except torch.cuda.OutOfMemoryError:
                if device.type != "cuda" or micro <= 1:
                    raise
                micro = monitor.micro_limit = max(1, micro//2)
            # Retry the same batch without updating the optimizer twice.
            optimizer.zero_grad(set_to_none=True)
            torch.cuda.empty_cache()
            monitor.record("lower_micro_batch", variable=key, epoch=epoch, step=step, micro=micro)
        scaler.unscale_(optimizer)
        norm = nn.utils.clip_grad_norm_(model.parameters(), options.grad_clip)
        scaler.step(optimizer)
        scaler.update()
        total += loss
        if step == 1 or step % 25 == 0 or step == steps:
            duration = max(time.monotonic() - started, 1e-6)
            rate = step*len(batch[0])/duration
            grad = float(norm)
            monitor.record("training", variable=key, epoch=epoch, step=step, steps=steps,
                           loss=loss, mean_loss=total/step, samples_s=rate, lr=lr, micro=micro,
                           grad_norm=grad if np.isfinite(grad) else None,
                           wait_fraction=elapsed_wait/duration,
                           peak_gpu_mib=torch.cuda.max_memory_allocated()/2**20 if device.type == "cuda" else 0)
            print(f"  step {step}/{steps} loss={total/step:.6g} lr={lr:g} "
                  f"{rate:.1f} samples/s data_wait={elapsed_wait/duration:.0%} micro={micro}")
        last = time.monotonic()
    return total / step


@torch.inference_mode()
def evaluate(model, stream, device, monitor, key, epoch):
    model.eval()
    scores = np.zeros((3, 7, 12))
    for step, batch in enumerate(stream, 1):
        options = monitor.check(key, epoch, step)
        for part in pieces(batch, min(options.micro_batch or len(batch[0]), monitor.micro_limit)):
            x, y, w = tensors(part, device)
            scale = torch.as_tensor(part[4], dtype=torch.float32, device=device)[:, None, None, None]
            values = score_terms(model(x) * scale, y * scale, w)
            np.add.at(scores, part[3], values.cpu().numpy())
    if not np.isfinite(scores).all() or (scores[:, :, 0] <= 0).any():
        raise ValueError("Incomplete validation. Increase --eval-steps to sample every depth.")
    n, se, base, ae, bias, ab, counts = scores[..., :7].transpose(2, 0, 1)
    return {"rmse": float(np.sqrt(se.sum()/n.sum())),
            "gradient_mae": float(scores[..., -1].sum() / n.sum()),
            "persistence": float(np.sqrt(base.sum()/n.sum())),
            "by_depth_lead": {**spatial_metrics(scores), "rmse": np.sqrt(se/n).tolist(), "mae": (ae/n).tolist(),
                              "bias": (bias/n).tolist(), "n": counts.astype(int).tolist(),
                              "mae_base": (ab/n).tolist(), "persistence": np.sqrt(base/n).tolist()}}


def run(args, device, catalogs, signature, units, monitor, loader, versions=None):
    checkpoint = resume(OUT)
    if checkpoint:
        # Initialization provenance stays with the saved weights. Verify every active setting.
        saved = checkpoint["signature"]
        experiment = {k: saved["experiment"][k] for k in signature["experiment"]}
        if dict(saved, experiment=experiment) != signature:
            raise SystemExit("Data or run settings changed. Preserve your previous run before restarting.")
        signature = saved
    start = checkpoint["epoch"] if checkpoint else 0
    monitor.micro_limit = checkpoint["micro_limit"] if checkpoint else args.batch
    print(f"Last saved epoch: {start}, target: {args.epochs}")
    if start > args.epochs:
        raise SystemExit("Choose --epochs >= last saved epoch")
    if start == args.epochs:
        print("Already at the requested epoch. No training or repeated test.")
        return
    torch.manual_seed(42)
    models, opts, scalers, stats = {}, {}, {}, {}
    spec = signature["experiment"]
    channels = signature["channels"]
    if not checkpoint:
        scales = {k: normalization(k, data["train"]) for k, data in catalogs.items()}
    for key in KEYS:
        model = models[key] = ResidualUNet(channels).to(device)
        if device.type == "cuda":
            model.to(memory_format=torch.channels_last)
        opt = opts[key] = torch.optim.AdamW(model.parameters(), lr=0.0003, weight_decay=0.0001,
                                           fused=device.type == "cuda")
        scaler = scalers[key] = torch.amp.GradScaler(device.type, enabled=device.type == "cuda")
        if checkpoint:
            state = checkpoint["models"][key]
            model.load_state_dict(state["weights"])
            opt.load_state_dict(state["optimizer"])
            scaler.load_state_dict(state["scaler"])
            stats[key] = state["stats"]
        else:
            stats[key] = scales
    del checkpoint
    for epoch in range(start+1, args.epochs+1):
        results = {}
        for key in KEYS:
            print(f"Epoch {epoch}/{args.epochs} {key}, {args.steps} steps")
            stream = loader.stream(key, catalogs[key]["train"], stats[key], 1000+epoch, args.steps,
                                   spec["focus_fraction"])
            loss = train_epoch(models[key], opts[key], scalers[key], stream, device,
                               monitor, key, epoch, args.steps, spec["gradient_weight"])
            monitor.record("validating", variable=key, epoch=epoch)
            stream = loader.stream(key, catalogs[key]["valid"], stats[key], 11, args.eval_steps)
            metrics = evaluate(models[key], stream, device, monitor, key, epoch)
            monitor.record("validation", variable=key, epoch=epoch, loss=loss, **metrics)
            print(f"  loss={loss:.6g} valid RMSE={metrics['rmse']:.6g} persistence={metrics['persistence']:.6g}")
            results[key] = dict(weights=models[key].state_dict(), optimizer=opts[key].state_dict(),
                                scaler=scalers[key].state_dict(), stats=stats[key],
                                units=units[key], loss=loss, validation=metrics)
        monitor.poll(force=True)
        check_versions(versions or {})
        save(OUT, dict(format=FORMAT, epoch=epoch, depths=DEPTHS,
                       signature=signature, models=results,
                       controls=monitor.options.model_dump(), micro_limit=monitor.micro_limit))
        print(f"Saved {slot(OUT, epoch)}")
        monitor.record("checkpoint", epoch=epoch, path=str(slot(OUT, epoch)))
        if monitor.options.should_stop(epoch):
            monitor.record("stopped", epoch=epoch)
            if monitor.options.stop_after_epoch:
                print("Stopped after checkpoint. Set stop_after_epoch: false before resuming.")
            else:
                print(f"Review checkpoint at epoch {epoch}. Resume with the same command after review.")
            return
    # Hold out test dates until the user has explicitly frozen a pair.
    monitor.record("finished", epoch=args.epochs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=CONFIG.epochs)
    parser.add_argument("--steps", type=int, default=CONFIG.steps, help="Training batches per variable per epoch")
    parser.add_argument("--eval-steps", type=int, default=CONFIG.eval_steps)
    parser.add_argument("--batch", type=int, default=CONFIG.batch)
    parser.add_argument("--workers", type=int, default=CONFIG.workers, choices=range(11),
                        help="Maximum CPU data workers. 0 disables parallel prefetch.")
    parser.add_argument("--device", choices=["cuda", "cpu"], default=device_name())
    args = parser.parse_args()
    if min(args.epochs, args.steps, args.batch, args.eval_steps) < 1 or args.batch * args.eval_steps < 3:
        parser.error("Use positive counts and at least three evaluation patches")
    device = torch.device(args.device)
    if device.type == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA unavailable. Check the training environment or explicitly select --device cpu")
    if device.type == "cuda":
        free, total = torch.cuda.mem_get_info()
        if free < 1536 * 2**20:
            parser.error("Insufficient free GPU memory to leave 1 GiB for other applications")
        torch.cuda.set_per_process_memory_fraction(min(0.80, (free-2**30)/total))
        torch.backends.cudnn.benchmark = True
    else:
        torch.set_num_threads(max(1, (os.cpu_count() or 4)//2))
    print(f"{ROOT} | {device} | checkpoints: {OUT}")
    catalogs, units, versions = {}, {}, {}
    spec = CONFIG.experiment
    signature = dict(size=SIZE, steps=args.steps, batch=args.batch, eval_steps=args.eval_steps,
                     splits=split_dates(), device=args.device, experiment=spec.model_dump(mode="json"),
                     channels=spec.channels)
    for key in KEYS:
        print(f"Checking {key}")
        catalogs[key], signature[key], units[key] = catalog(key, versions=versions)
    attach_inputs(catalogs, signature, versions)
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    with exclusive(WORK), PatchLoader(args.batch, args.workers, spec.channels) as loader:
        monitor = Monitor(WORK)
        try:
            run(args, device, catalogs, signature, units, monitor, loader, versions)
        except (Exception, KeyboardInterrupt) as exc:
            monitor.record("interrupted", reason=type(exc).__name__)
            raise


if __name__ == "__main__":
    main()
