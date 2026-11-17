"""Frozen, offline satellite U-Net development; no final labels or app mutations."""
import argparse
import asyncio
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

from independent_landcover import BANDS, TRUTH, confusion, distance, metrics, sha, write
from develop_spatial_landcover import OfflineData


async def dense_grid(data, sample):
    if sample['split'] not in ('train', 'validation') or len(sample['dates']) != 1:
        raise ValueError('Only frozen development observations allowed')
    _, files = await data.listing(sample['dates'][0])
    names = [next(n for n in files if '_'+b+'_' in n) for b in (*BANDS, 'SCL')]
    bands = [await data.asset(n) for n in names]; label = await data.asset(sample['label'])
    if label[0].shape != (2, 256, 256) or np.any(label[0][0] > 7):
        raise ValueError('Invalid consensus label')
    if any(b[0].shape != (1, 256, 256) or b[1] != label[1] or b[2] != label[2] for b in bands):
        raise ValueError('Grid alignment failure')
    clear = bands[-1][3] & np.isin(bands[-1][0][0], [4, 5, 6, 7])
    for b in bands[:-1]:
        clear &= b[3]
    valid = clear & label[3] & (label[0][0] > 0) & (label[0][1] >= 90)
    refl = np.clip(np.concatenate([b[0] for b in bands[:-1]]).astype('float32')/10000, 0, 1)
    _, green, red, nir, swir, _ = refl
    def ratio(a, b):
        return np.divide(a-b, a+b, out=np.zeros_like(a), where=np.abs(a+b) > 1e-6)
    x = np.concatenate([refl, np.stack([ratio(nir, red), ratio(green, nir), ratio(swir, nir)])])
    y = np.where(valid, TRUTH[label[0][0]], 255).astype('uint8')
    assert np.isfinite(x).all()
    return x, clear, y, {**sample, 'valid_pixels': int(valid.sum()),
        'excluded_pixels': int(valid.size-valid.sum()), 'class_support': np.bincount(y[valid], minlength=4).tolist()}


def make_model():
    import torch
    from torch import nn

    def block(a, b):
        return nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.GroupNorm(4, b), nn.ReLU(),
                             nn.Conv2d(b, b, 3, padding=1), nn.GroupNorm(4, b), nn.ReLU())

    class UNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.e1 = block(10, 16); self.e2 = block(16, 32); self.e3 = block(32, 64)
            self.d2 = block(96, 32); self.d1 = block(48, 16); self.out = nn.Conv2d(16, 4, 1)

        def forward(self, x):
            e1 = self.e1(x); e2 = self.e2(nn.functional.max_pool2d(e1, 2))
            e3 = self.e3(nn.functional.max_pool2d(e2, 2))
            d2 = self.d2(torch.cat([nn.functional.interpolate(e3, size=e2.shape[-2:], mode='bilinear', align_corners=False), e2], 1))
            d1 = self.d1(torch.cat([nn.functional.interpolate(d2, size=e1.shape[-2:], mode='bilinear', align_corners=False), e1], 1))
            return self.out(d1)
    return UNet()


def normalize(x, clear, mean, std):
    return np.concatenate([np.where(clear[None], (x-mean[:, None, None])/std[:, None, None], 0), clear[None]]).astype('float32')


def self_check():
    import torch
    torch.manual_seed(20261106); torch.set_num_threads(2)
    x = np.ones((9, 32, 32), dtype='float32'); mask = np.zeros((32, 32), dtype=bool)
    assert not normalize(x, mask, np.ones(9), np.ones(9)).any()
    mask[8:24, 8:24] = True
    a = normalize(x, mask, np.ones(9), np.ones(9))
    changed = x.copy(); changed[:, ~mask] = 99
    np.testing.assert_array_equal(a, normalize(changed, mask, np.ones(9), np.ones(9)))
    model = make_model(); logits = model(torch.from_numpy(a[None]))
    assert logits.shape == (1, 4, 32, 32) and torch.isfinite(logits).all()
    y = torch.full((1, 32, 32), 255, dtype=torch.long); y[:, 8:24, 8:24] = 1
    loss = torch.nn.functional.cross_entropy(logits, y, ignore_index=255); loss.backward()
    assert torch.isfinite(loss) and all(torch.isfinite(p.grad).all() for p in model.parameters())
    print('Dense preprocessing, dimensions, ignored-label loss and gradients passed', flush=True)


async def run(args):
    import torch
    out = args.output
    if (out/'results.json').exists() or list(out.glob('epoch-*.pt')):
        raise ValueError('Refusing to overwrite an earlier experiment')
    protocol = json.loads((out/'protocol.json').read_text())
    manifest = json.loads((out/'development-manifest.json').read_text())
    assert protocol['script_sha256'] == sha(Path(__file__).read_bytes())
    assert manifest['protocol_sha256'] == sha((out/'protocol.json').read_bytes())
    parent_path = args.previous/'development-results.json' if args.previous.is_dir() else args.previous
    parent_bytes = parent_path.read_bytes()
    assert protocol['previous_results_sha256'] == sha(parent_bytes)
    previous = json.loads(parent_bytes)
    samples = manifest['samples']
    assert {s['split'] for s in samples} == {'train', 'validation'}
    assert not {s['tile'] for s in samples if s['split']=='train'} & {s['tile'] for s in samples if s['split']=='validation'}
    assert min(distance(a['centre'], b['centre']) for a in samples if a['split']=='train' for b in samples if b['split']=='validation') > 100
    torch.manual_seed(20261106); torch.set_num_threads(2); rng = np.random.default_rng(20261106)
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    if device != protocol['device'] or torch.__version__ != protocol['torch_version']:
        raise ValueError('Runtime differs from frozen protocol')
    train, valid = [], []
    async with OfflineData(args.cache) as data:
        for s in samples:
            loaded = await dense_grid(data, s)
            (train if s['split']=='train' else valid).append(loaded)
        assert data.assets == previous['assets']
    # Train-only image statistics; labels are never input channels.
    count = sum(int(clear.sum()) for _, clear, _, _ in train)
    mean = sum(x[:, clear].sum(1, dtype='float64') for x, clear, _, _ in train)/count
    second = sum((x[:, clear]**2).sum(1, dtype='float64') for x, clear, _, _ in train)/count
    std = np.maximum(np.sqrt(np.maximum(second-mean**2, 0)), 1e-3)
    sets = {}
    for split, rows in [('train', train), ('validation', valid)]:
        assert np.sum([r[3]['class_support'] for r in rows], axis=0).tolist() == previous['support'][split]['counts']
        sets[split] = [(normalize(x, c, mean, std), y, meta) for x, c, y, meta in rows if meta['valid_pixels']]
    excluded = [m for _, _, _, m in train+valid if not m['valid_pixels']]
    del train, valid
    counts = np.asarray(previous['support']['train']['counts'])
    weights = np.sqrt(counts.sum()/counts); weights /= weights.mean()
    model = make_model().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001, weight_decay=.0001)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=60, eta_min=.00001)
    loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32, device=device), ignore_index=255)
    history = []; start_training = time.monotonic()
    for epoch in range(1, 61):
        model.train(); patches = []
        for x, y, _ in sets['train']:
            valid_positions = np.argwhere(y != 255)
            for _ in range(4):
                # Choose any labelled center uniformly, without oversampling a class.
                cy, cx = valid_positions[rng.integers(len(valid_positions))]
                top, left = int(np.clip(cy-32, 0, 192)), int(np.clip(cx-32, 0, 192))
                px, py = x[:, top:top+64, left:left+64], y[top:top+64, left:left+64]
                rotation = int(rng.integers(4)); px = np.rot90(px, rotation, (1, 2)); py = np.rot90(py, rotation)
                if rng.random() < .5:
                    px, py = px[:, :, ::-1], py[:, ::-1]
                patches.append((px, py))
        order = rng.permutation(len(patches)); losses = []
        for start in range(0, len(order), 16):
            batch = [patches[i] for i in order[start:start+16]]
            bx = torch.from_numpy(np.stack([p[0] for p in batch])).to(device)
            by = torch.from_numpy(np.stack([p[1] for p in batch]).astype('int64')).to(device)
            optimizer.zero_grad(set_to_none=True); loss = loss_fn(model(bx), by)
            if not torch.isfinite(loss):
                raise ValueError('Nonfinite training loss')
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 5, error_if_nonfinite=True)
            optimizer.step(); losses.append(float(loss.detach().cpu()))
        scheduler.step(); history.append({'epoch': epoch, 'train_loss': float(np.mean(losses))})
        if epoch in (20, 40, 60):
            torch.save({'state_dict': {k: v.detach().cpu() for k, v in model.state_dict().items()},
                        'mean': torch.tensor(mean), 'std': torch.tensor(std), 'epoch': epoch}, out/f'epoch-{epoch}.pt')
        print('Epoch', epoch, 'train loss', history[-1]['train_loss'], 'elapsed', round(time.monotonic()-start_training, 1), flush=True)
    training_seconds = time.monotonic()-start_training
    write(out/'training.json', {'history': history, 'seconds': training_seconds, 'mean': mean.tolist(), 'std': std.tolist(), 'weights': weights.tolist()})
    outcomes = {}
    for epoch in (20, 40, 60):
        artifact = out/f'epoch-{epoch}.pt'; saved = torch.load(artifact, weights_only=True, map_location='cpu')
        model.load_state_dict(saved['state_dict']); model.eval(); cm = np.zeros((4, 4), dtype='int64'); rows = []; timings = []
        with torch.inference_mode():
            for x, y, meta in sets['validation']:
                started = time.monotonic(); logits = model(torch.from_numpy(x[None]).to(device))
                if not torch.isfinite(logits).all():
                    raise ValueError('Nonfinite predictions')
                pred = logits.argmax(1)[0].cpu().numpy(); timings.append(time.monotonic()-started)
                mask = y != 255; matrix = confusion(y[mask], pred[mask]); cm += matrix
                rows.append({**meta, 'metrics': metrics(matrix)})
        outcomes[str(epoch)] = {'metrics': metrics(cm), 'samples': rows, 'inference_seconds': timings,
                                'artifact_sha256': sha(artifact.read_bytes())}
        print('Validation checkpoint', epoch, outcomes[str(epoch)]['metrics'], flush=True)
    selected = max(outcomes, key=lambda n: (outcomes[n]['metrics']['mean_iou'], outcomes[n]['metrics']['balanced_accuracy']))
    m = outcomes[selected]['metrics']
    gates = {'support': all(s['qualified'] for s in previous['support'].values()), 'accuracy': m['pixel_accuracy'] >= .7,
        'mean_iou': m['mean_iou'] >= .5, 'balanced_accuracy': m['balanced_accuracy'] >= .6,
        'minimum_class_iou': all(v is not None and v >= .25 for v in m['class_iou'].values())}
    write(out/'results.json', {'protocol': protocol, 'selected': selected, 'candidates': outcomes, 'excluded': excluded,
        'support': previous['support'], 'assets': data.assets, 'development_gates': gates, 'ready_for_untouched_test': all(gates.values()),
        'final_test_opened': False, 'training_seconds': training_seconds, 'device': device,
        'peak_rss_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2})
    print('Development gates', gates, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packages', type=Path, required=True)
    parser.add_argument('--output', type=Path); parser.add_argument('--previous', type=Path); parser.add_argument('--cache', type=Path)
    parser.add_argument('--self-check', action='store_true')
    args = parser.parse_args(); sys.path.insert(0, str(args.packages))
    if args.self_check:
        self_check()
    else:
        if not all((args.output, args.previous, args.cache)):
            parser.error('--output, --previous and --cache required')
        self_check(); asyncio.run(run(args))
