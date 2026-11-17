"""Single frozen U-Net experiment on newly acquired DW development geography."""
import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

from independent_landcover import confusion, metrics, sha, write, OLD_MAP
from develop_expanded_satellite_unet import make_model, normalize

PRIOR = Path('backend/validation/expanded-geography-20261106T163100Z/epoch-40.pt')
PRIOR_SHA256 = '2682b86e79f4175cdcb5747e55b77197f1cbcb3541d02b958faa35d142b25e54'


def load_data(out):
    dataset = json.loads((out/'dataset.json').read_text())
    manifest = json.loads((out/'development-manifest.json').read_text())
    assert dataset['manifest_sha256'] == sha((out/'development-manifest.json').read_bytes())
    assert not dataset['final_test_opened'] and len(dataset['samples']) == len(manifest['samples']) == 176
    sets = {'train': [], 'validation': []}; support = {}; excluded = []; hashes = set()
    for row, frozen in zip(dataset['samples'], manifest['samples'], strict=True):
        assert row['id'] == frozen['dw_id'] and row['split'] == frozen['split']
        path = out/'data'/(sha(row['id'].encode())+'.npz')
        assert sha(path.read_bytes()) == row['npz_sha256']
        assert row['label_sha256'] not in hashes
        hashes.add(row['label_sha256'])
        with np.load(path, allow_pickle=False) as d:
            x, clear, y = d['x'], d['clear'], d['y']
        assert x.shape == (9, 256, 256) and clear.shape == y.shape == (256, 256)
        assert np.isfinite(x).all() and set(np.unique(y)).issubset({0, 1, 2, 3, 255})
        counts = np.bincount(y[y != 255], minlength=4)
        assert counts.tolist() == row['class_support'] and int(counts.sum()) == row['valid_pixels']
        if counts.sum():
            sets[row['split']].append((x, clear, y, row))
        else:
            excluded.append(row)
    for split, rows in sets.items():
        counts = np.array([r[3]['class_support'] for r in rows])
        support[split] = {'chips': len(rows), 'counts': counts.sum(0).tolist(), 'regions_per_class': (counts > 0).sum(0).tolist()}
        minimum = 100000 if split == 'train' else 20000
        support[split]['qualified'] = bool(len(rows) >= (100 if split == 'train' else 36)
            and (counts.sum(0) >= minimum).all() and ((counts > 0).sum(0) >= 8).all())
    return sets, support, excluded


def freeze(out, packages):
    import torch
    target = out/'training-protocol.json'
    if target.exists():
        raise ValueError('Training protocol already frozen')
    _, support, excluded = load_data(out)
    write(out/'support.json', {'support': support, 'excluded': excluded, 'final_test_opened': False})
    if not all(s['qualified'] for s in support.values()):
        raise ValueError('Frozen sample/class support gate failed; no training or final test permitted')
    write(target, {'script_sha256': sha(Path(__file__).read_bytes()),
        'shared_model_script_sha256': sha(Path('scripts/develop_expanded_satellite_unet.py').read_bytes()),
        'dataset_sha256': sha((out/'dataset.json').read_bytes()),
        'geography_protocol_sha256': sha((out/'protocol.json').read_bytes()),
        'prior_lcn_checkpoint_sha256': PRIOR_SHA256,
        'torch_version': torch.__version__, 'device': 'cpu', 'threads': 2, 'seed': 20261107,
        'epochs': 60, 'checkpoints': [20, 40, 60], 'patches_per_chip_per_epoch': 4, 'patch_size': 64,
        'optimizer': 'AdamW lr.001 weight_decay.0001; cosine60 eta_min.00001; clip5; crossentropy sqrt inverse class prevalence; ignore255',
        'selection': 'Maximum validation mIoU then balanced accuracy, fixed checkpoints only.',
        'preprocessing': 'Existing six reflectance bands plus3 ratios, train-only clear-pixel mean/std, masked10th channel; no labels as features. Random uniform valid-centred64 crops; rotations/flips.',
        'baselines': 'Training-majority, fixed prior LCN epoch40 and original production model (RGB gain2.5, app bilinear512, nearest256) on exactly same validation pixels.',
        'final_test_opened': False})
    print(json.dumps(support), flush=True)


def run(out):
    import torch
    from app.landcover import read_rgb, predict_labels, png_data_uri
    import base64
    if (out/'results.json').exists() or list(out.glob('epoch-*.pt')):
        raise ValueError('Refusing to overwrite training artifacts')
    protocol = json.loads((out/'training-protocol.json').read_text())
    assert protocol['script_sha256'] == sha(Path(__file__).read_bytes())
    assert protocol['shared_model_script_sha256'] == sha(Path('scripts/develop_expanded_satellite_unet.py').read_bytes())
    assert protocol['dataset_sha256'] == sha((out/'dataset.json').read_bytes())
    assert protocol['torch_version'] == torch.__version__
    sets, support, excluded = load_data(out)
    assert all(s['qualified'] for s in support.values())
    torch.manual_seed(protocol['seed']); torch.set_num_threads(2); rng = np.random.default_rng(protocol['seed'])
    count = sum(int(c.sum()) for _, c, _, _ in sets['train'])
    mean = sum(x[:, c].sum(1, dtype='float64') for x, c, _, _ in sets['train'])/count
    second = sum((x[:, c]**2).sum(1, dtype='float64') for x, c, _, _ in sets['train'])/count
    std = np.maximum(np.sqrt(np.maximum(second-mean*mean, 0)), 1e-3)
    majority = int(np.argmax(support['train']['counts']))
    assert sha(PRIOR.read_bytes()) == PRIOR_SHA256
    prior_saved = torch.load(PRIOR, weights_only=True, map_location='cpu')
    prior_model = make_model(); prior_model.load_state_dict(prior_saved['state_dict']); prior_model.eval()
    baselines = {k: np.zeros((4, 4), dtype='int64') for k in ['production', 'training_majority', 'prior_lcn_epoch40']}
    for x, clear, y, _ in sets['validation']:
        rgb = np.round(np.clip(x[[2, 1, 0]]*2.5, 0, 1)*255).astype('uint8')
        rgba = np.concatenate([rgb, (clear.astype('uint8')*255)[None]])
        rgb512, _ = read_rgb(base64.b64decode(png_data_uri(rgba).split(',')[1]))
        pred = OLD_MAP[predict_labels(rgb512)[1::2, 1::2]]; mask = y != 255
        baselines['production'] += confusion(y[mask], pred[mask])
        baselines['training_majority'] += confusion(y[mask], np.full(mask.sum(), majority))
        with torch.inference_mode():
            prior_x = normalize(x, clear, prior_saved['mean'].numpy(), prior_saved['std'].numpy())
            prior_logits = prior_model(torch.from_numpy(prior_x[None]))
            assert torch.isfinite(prior_logits).all()
            prior_pred = prior_logits.argmax(1)[0].numpy()
        baselines['prior_lcn_epoch40'] += confusion(y[mask], prior_pred[mask])
    sets = {s: [(normalize(x, c, mean, std), y, meta) for x, c, y, meta in rows] for s, rows in sets.items()}
    counts = np.asarray(support['train']['counts']); weights = np.sqrt(counts.sum()/counts); weights /= weights.mean()
    torch.manual_seed(protocol['seed'])
    model = make_model(); optimizer = torch.optim.AdamW(model.parameters(), lr=.001, weight_decay=.0001)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=60, eta_min=.00001)
    loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32), ignore_index=255)
    history = []; started = time.monotonic()
    for epoch in range(1, 61):
        model.train(); patches = []
        for x, y, _ in sets['train']:
            positions = np.argwhere(y != 255)
            for _ in range(4):
                cy, cx = positions[rng.integers(len(positions))]
                top, left = int(np.clip(cy-32, 0, 192)), int(np.clip(cx-32, 0, 192))
                px, py = x[:, top:top+64, left:left+64], y[top:top+64, left:left+64]
                k = int(rng.integers(4)); px, py = np.rot90(px, k, (1, 2)), np.rot90(py, k)
                if rng.random() < .5:
                    px, py = px[:, :, ::-1], py[:, ::-1]
                patches.append((px, py))
        order = rng.permutation(len(patches)); losses = []
        for start in range(0, len(order), 16):
            batch = [patches[i] for i in order[start:start+16]]
            bx = torch.from_numpy(np.stack([p[0] for p in batch]))
            by = torch.from_numpy(np.stack([p[1] for p in batch]).astype('int64'))
            optimizer.zero_grad(set_to_none=True); loss = loss_fn(model(bx), by)
            if not torch.isfinite(loss):
                raise ValueError('Nonfinite training loss')
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 5, error_if_nonfinite=True)
            optimizer.step(); losses.append(float(loss.detach()))
        scheduler.step(); history.append({'epoch': epoch, 'loss': float(np.mean(losses))})
        if epoch in (20, 40, 60):
            torch.save({'state_dict': model.state_dict(), 'mean': torch.tensor(mean), 'std': torch.tensor(std), 'epoch': epoch}, out/f'epoch-{epoch}.pt')
        print('epoch', epoch, 'loss', history[-1]['loss'], 'seconds', round(time.monotonic()-started, 1), flush=True)
    training_seconds = time.monotonic()-started
    write(out/'training.json', {'history': history, 'seconds': training_seconds})
    outcomes = {}
    with torch.inference_mode():
        for epoch in (20, 40, 60):
            path = out/f'epoch-{epoch}.pt'; saved = torch.load(path, weights_only=True)
            model.load_state_dict(saved['state_dict']); model.eval(); cm = np.zeros((4, 4), dtype='int64'); rows = []; timings = []
            for x, y, meta in sets['validation']:
                start = time.monotonic(); logits = model(torch.from_numpy(x[None])); timings.append(time.monotonic()-start)
                if not torch.isfinite(logits).all():
                    raise ValueError('Nonfinite predictions')
                pred = logits.argmax(1)[0].numpy(); mask = y != 255; m = confusion(y[mask], pred[mask]); cm += m
                rows.append({**meta, 'metrics': metrics(m)})
            outcomes[str(epoch)] = {'metrics': metrics(cm), 'samples': rows, 'inference_seconds': timings, 'artifact_sha256': sha(path.read_bytes())}
            print('validation', epoch, outcomes[str(epoch)]['metrics'], flush=True)
    selected = max(outcomes, key=lambda k: (outcomes[k]['metrics']['mean_iou'], outcomes[k]['metrics']['balanced_accuracy']))
    m = outcomes[selected]['metrics']; gates = {'support': all(s['qualified'] for s in support.values()),
        'accuracy': m['pixel_accuracy'] >= .7, 'mean_iou': m['mean_iou'] >= .5,
        'balanced_accuracy': m['balanced_accuracy'] >= .6,
        'every_class_iou': all(v is not None and v >= .25 for v in m['class_iou'].values())}
    matrices = np.array([r['metrics']['confusion_matrix'] for r in outcomes[selected]['samples']]); bootstrap = []
    for _ in range(2000):
        b = metrics(matrices[rng.integers(len(matrices), size=len(matrices))].sum(0))
        bootstrap.append([b[k] for k in ['pixel_accuracy', 'mean_iou', 'balanced_accuracy', 'macro_f1']])
    write(out/'results.json', {'selected': selected, 'candidates': outcomes, 'development_gates': gates,
        'ready_for_untouched_test': all(gates.values()), 'final_test_opened': False, 'support': support, 'excluded': excluded,
        'baselines': {k: metrics(v) for k, v in baselines.items()}, 'training_seconds': training_seconds,
        'peak_rss_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2,
        'bootstrap95': dict(zip(['pixel_accuracy', 'mean_iou', 'balanced_accuracy', 'macro_f1'], np.quantile(bootstrap, [.025, .975], axis=0).T.tolist())),
        'limitations': ['New development geography; final test not opened.', 'Deliberately class-stratified sample, not an estimate of global prevalence.',
                        'Single expert labels, reprocessed acquisitions and incomplete annotation; flooded vegetation excluded.',
                        'Four grouped classes cannot validate separate buildings/roads; multispectral inputs cannot replace the RGB upload pipeline.']})
    print('gates', gates, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--packages', type=Path, required=True); p.add_argument('--freeze', action='store_true')
    args = p.parse_args(); sys.path.insert(0, str(args.packages))
    if args.freeze:
        freeze(args.output, args.packages)
    else:
        run(args.output)
