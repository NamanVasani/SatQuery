"""Offline development-only spatial experiment. Never opens a final-test split.

Requires the isolated research packages used by develop_satellite_trees.py.
The frozen protocol/manifest and previous asset hashes are mandatory inputs.
"""
import argparse
import asyncio
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

from independent_landcover import BANDS, TRUTH, Data, confusion, distance, metrics, sha, write


def context_features(reflectance, clear):
    from scipy.ndimage import uniform_filter

    if reflectance.shape != (6, *clear.shape) or not np.isfinite(reflectance).all():
        raise ValueError("Invalid six-band grid")
    blue, green, red, nir, swir, swir2 = reflectance
    def ratio(a, b):
        return np.divide(a-b, a+b, out=np.zeros_like(a), where=np.abs(a+b) > 1e-6)
    base = np.concatenate([reflectance, np.stack([ratio(nir, red), ratio(green, nir), ratio(swir, nir)])])
    # Only image quality enters context. Label presence/confidence cannot be an input.
    mask = clear.astype('float32')
    masked = base * mask
    result = [base]
    for size in (5, 21):
        fraction = uniform_filter(mask, size=size, mode='constant', cval=0)
        denominator = np.maximum(fraction, 1e-6)
        mean = uniform_filter(masked, size=(1, size, size), mode='constant', cval=0) / denominator
        second = uniform_filter(base*masked, size=(1, size, size), mode='constant', cval=0) / denominator
        std = np.sqrt(np.maximum(second-mean*mean, 0))
        result.extend([mean, std, fraction[None]])
    features = np.concatenate(result).astype('float32')
    if not np.isfinite(features).all():
        raise ValueError("Nonfinite spatial features")
    return features


class OfflineData(Data):
    async def get(self, *args, **kwargs):
        raise RuntimeError("Cache miss: this experiment is deliberately offline")


async def load_grid(data, sample):
    if sample['split'] not in ('train', 'validation') or len(sample['dates']) != 1:
        raise ValueError("Only frozen development single-observation chips are permitted")
    _, files = await data.listing(sample['dates'][0])
    names = [next(n for n in files if '_'+band+'_' in n) for band in (*BANDS, 'SCL')]
    assets = [await data.asset(n) for n in names]
    label = await data.asset(sample['label'])
    if label[0].shape != (2, 256, 256) or np.any(label[0][0] > 7):
        raise ValueError("Invalid consensus label")
    if any(a[0].shape != (1, 256, 256) or a[1] != label[1] or a[2] != label[2] for a in assets):
        raise ValueError("Source/label grid mismatch")
    image_valid = assets[-1][3] & np.isin(assets[-1][0][0], [4, 5, 6, 7])
    for band in assets[:-1]:
        image_valid &= band[3]
    valid = image_valid & label[3] & (label[0][0] > 0) & (label[0][1] >= 90)
    reflectance = np.clip(np.concatenate([a[0] for a in assets[:-1]]).astype('float32')/10000, 0, 1)
    features = context_features(reflectance, image_valid)[:, valid].T
    y = TRUTH[label[0][0][valid]]
    meta = {**sample, 'valid_pixels': int(valid.sum()), 'excluded_pixels': int(valid.size-valid.sum()),
            'class_support': np.bincount(y, minlength=4).tolist(), 'source_assets': names+[sample['label']]}
    return features, y, meta


def self_check():
    grid = np.full((6, 32, 32), .25, dtype='float32')
    mask = np.ones((32, 32), dtype=bool)
    features = context_features(grid, mask)
    assert features.shape == (47, 32, 32)
    np.testing.assert_allclose(features[9:15], .25, atol=1e-6)
    np.testing.assert_allclose(features[18:27], 0, atol=1e-6)
    # Invalid pixels cannot bleed extreme reflectance into valid-neighbour context.
    mask[:, :16] = False
    changed = grid.copy(); changed[:, :, :16] = 1
    np.testing.assert_allclose(context_features(changed, mask)[9:], context_features(grid, mask)[9:], atol=1e-6)
    empty = context_features(grid, np.zeros_like(mask))
    assert np.isfinite(empty).all() and not empty[9:].any()
    try:
        context_features(grid * np.nan, mask)
    except ValueError:
        pass
    else:
        raise AssertionError('Nonfinite inputs accepted')
    print('Spatial feature checks passed', flush=True)


async def run(args):
    from sklearn.ensemble import HistGradientBoostingClassifier, ExtraTreesClassifier
    from threadpoolctl import threadpool_limits
    import joblib

    output = args.output
    if (output/'results.json').exists():
        raise ValueError('Existing outcomes cannot be overwritten')
    protocol = json.loads((output/'protocol.json').read_text())
    manifest = json.loads((output/'development-manifest.json').read_text())
    assert manifest['protocol_sha256'] == sha((output/'protocol.json').read_bytes())
    assert protocol['script_sha256'] == sha(Path(__file__).read_bytes())
    previous_bytes = (args.previous/'development-results.json').read_bytes()
    assert protocol['previous_results_sha256'] == sha(previous_bytes)
    previous = json.loads(previous_bytes)
    assert manifest['geography_verified']
    samples = manifest['samples']
    assert {s['split'] for s in samples} == {'train', 'validation'}
    train = [s for s in samples if s['split'] == 'train']
    validation = [s for s in samples if s['split'] == 'validation']
    assert not {s['tile'] for s in train} & {s['tile'] for s in validation}
    assert min(distance(a['centre'], b['centre']) for a in train for b in validation) > 100
    rng = np.random.default_rng(20261106)
    xx, yy, ww, metadata = [], [], [], []
    old_rows = {s['chip']: s for s in previous['candidates'][previous['selected']]['samples']}
    async with OfflineData(args.cache) as data:
        for s in train:
            x, y, meta = await load_grid(data, s); metadata.append(meta)
            chosen, weights = [], []
            for cls in range(4):
                pool = np.flatnonzero(y == cls); count = min(1024, len(pool))
                if count:
                    chosen.extend(rng.choice(pool, count, replace=False))
                    weights.extend([len(pool)/count]*count)
            ix = np.asarray(chosen, dtype='int64')
            xx.append(x[ix]); yy.append(y[ix]); ww.append(np.asarray(weights))
        x, y, weights = np.concatenate(xx), np.concatenate(yy), np.concatenate(ww)
        weights /= weights.mean()
        assert np.isfinite(x).all() and set(np.unique(y)) == {0, 1, 2, 3}
        models = {
            'spatial-hist': HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=31,
                learning_rate=.1, l2_regularization=1, early_stopping=False, random_state=20261106),
            'spatial-extra': ExtraTreesClassifier(n_estimators=96, max_depth=24, min_samples_leaf=4,
                random_state=20261106, n_jobs=2),
        }
        outcomes = {}
        with threadpool_limits(limits=2):
            for name, model in models.items():
                started = time.monotonic(); model.fit(x, y, sample_weight=weights)
                elapsed = time.monotonic()-started
                artifact = output/(name+'.joblib'); joblib.dump(model, artifact)
                matrix = np.zeros((4, 4), dtype='int64'); rows = []; timings = []
                for s in validation:
                    started = time.monotonic(); vx, vy, meta = await load_grid(data, s)
                    assert meta['class_support'] == old_rows[s['chip']]['class_support']
                    if not len(vy):
                        rows.append({**meta, 'excluded': 'No valid pixels'}); continue
                    prediction = model.predict(vx); timings.append(time.monotonic()-started)
                    cm = confusion(vy, prediction); matrix += cm
                    rows.append({**meta, 'metrics': metrics(cm)})
                outcomes[name] = {'metrics': metrics(matrix), 'samples': rows,
                    'training_seconds': elapsed, 'inference_with_loading_seconds': timings,
                    'artifact_sha256': sha(artifact.read_bytes())}
                print(name, outcomes[name]['metrics'], flush=True)
        assert data.assets == previous['assets'], 'Assets differ from the frozen parent experiment'
        bundles = {'train': set(), 'validation': set()}
        for s in samples:
            names = [next(n for n in data.assets if n.startswith(s['dates'][0]) and '_'+b+'_' in n) for b in BANDS]
            bundles[s['split']].add(tuple(data.assets[n] for n in names))
        assert not bundles['train'] & bundles['validation']
    selected = max(outcomes, key=lambda n: (outcomes[n]['metrics']['mean_iou'], outcomes[n]['metrics']['balanced_accuracy']))
    m = outcomes[selected]['metrics']
    gates = {'support': all(s['qualified'] for s in previous['support'].values()),
             'accuracy': m['pixel_accuracy'] >= .7, 'mean_iou': m['mean_iou'] >= .5,
             'balanced_accuracy': m['balanced_accuracy'] >= .6,
             'minimum_class_iou': all(v is not None and v >= .25 for v in m['class_iou'].values())}
    assert np.sum([m['class_support'] for m in metadata], axis=0).tolist() == previous['support']['train']['counts']
    summaries = {}
    for name, row in outcomes.items():
        tiles, continents = {}, {}
        for sample in row['samples']:
            if 'metrics' not in sample:
                continue
            cm = np.asarray(sample['metrics']['confusion_matrix'])
            tiles.setdefault(sample['tile'], np.zeros((4, 4), dtype='int64')); tiles[sample['tile']] += cm
            continents.setdefault(sample['region'], np.zeros((4, 4), dtype='int64')); continents[sample['region']] += cm
        cms = np.stack(list(tiles.values())); boot = np.random.default_rng(20261106); draws = []
        keys = ('pixel_accuracy', 'mean_iou', 'balanced_accuracy', 'macro_f1')
        for _ in range(2000):
            score = metrics(cms[boot.integers(len(cms), size=len(cms))].sum(0))
            draws.append([score[k] for k in keys])
        summaries[name] = {'bootstrap_95': dict(zip(keys, np.quantile(draws, [.025, .975], axis=0).T.tolist())),
                           'tiles': {k: metrics(v) for k, v in tiles.items()},
                           'continents': {k: metrics(v) for k, v in continents.items()}}
    write(output/'results.json', {'protocol': protocol, 'selected': selected, 'candidates': outcomes,
          'uncertainty': summaries, 'support': previous['support'], 'train_samples': metadata,
          'assets': data.assets, 'development_gates': gates, 'ready_for_untouched_test': all(gates.values()),
          'final_test_opened': False, 'peak_rss_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2})
    print('Development gates', gates, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--packages', type=Path, required=True)
    p.add_argument('--output', type=Path)
    p.add_argument('--previous', type=Path)
    p.add_argument('--cache', type=Path)
    p.add_argument('--self-check', action='store_true')
    args = p.parse_args(); sys.path.insert(0, str(args.packages))
    if args.self_check:
        self_check()
    else:
        if not all((args.output, args.previous, args.cache)):
            p.error('--output, --previous and --cache are required to train')
        self_check(); asyncio.run(run(args))
