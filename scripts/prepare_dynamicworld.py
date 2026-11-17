"""Freeze geographically separated development data from human-labelled DW training tiles.

The provider's validation/test archives are deliberately not inputs to this script.
Only metadata and archive filenames are read during selection, never label pixels.
"""
import argparse
import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from independent_landcover import distance, sha, write

ROOT = Path(__file__).resolve().parents[1]
SEED = 'SatQuery-DW-development-20261107-v1'


def rank(name):
    return hashlib.sha256((SEED + name).encode()).hexdigest()


def select(rows, names, excluded):
    chosen = []
    counts = {}
    for split, target in [('validation', 12), ('train', 32)]:
        for stratum in ['built', 'water', 'woody', 'other']:
            count = 0
            for row in sorted(rows, key=lambda r: rank(r['dw_id'])):
                if row['labeler'] != 'Experts' or row['dw_id'] not in names:
                    continue
                tile = row['S2_GEE_ID'].rsplit('_T', 1)[-1]
                if not re.fullmatch(r'\d{2}[A-Z]{3}', tile):
                    raise ValueError('Missing acquisition tile identity')
                assigned = 'validation' if int(rank(tile)[:8], 16) % 5 == 0 else 'train'
                if assigned != split or float(row['Clouds'] or 0) > .05:
                    continue
                fractions = {'built': float(row['Built_Area'] or 0),
                             'water': float(row['Water'] or 0),
                             'woody': float(row['Trees'] or 0) + float(row['Scrub'] or 0),
                             'other': sum(float(row[k] or 0) for k in ['Grass', 'Crops', 'Bare_Ground', 'Snow_Ice'])}
                category = 'built' if fractions['built'] >= .05 else max(fractions, key=fractions.get)
                if category != stratum:
                    continue
                centre = [float(row['lon']), float(row['lat'])]
                if any(distance(centre, p) < 100 for p in excluded):
                    continue
                if any(s['tile'] == tile or distance(centre, s['centre']) < 100 for s in chosen):
                    continue
                chosen.append({**row, 'split': split, 'tile': tile, 'centre': centre,
                               'stratum': stratum, 'label_entry': names[row['dw_id']]})
                count += 1
                if count == target:
                    break
            counts[split + '/' + stratum] = count
            if count != target:
                raise ValueError(f'Frozen sample requirement unmet: {split}/{stratum}: {count}/{target}')
    return chosen, counts


def main(out):
    if (out/'protocol.json').exists() or (out/'development-manifest.json').exists():
        raise ValueError('Refusing to overwrite a frozen experiment')
    metadata = out/'training-metadata.json'
    archive = out/'Experts_tiles.zip'
    if sha((out/'metadata.xlsx').read_bytes()) != '8ef75a929a07065fc18e446b8156f82d7688b17fdf4505556af4d93ba490e2f5':
        raise ValueError('Unexpected metadata version')
    if sha(archive.read_bytes()) != '63bc6c4fefcf6192411a101c8c289701e27c030234ac9059571950ed55760623':
        raise ValueError('Unexpected expert training archive version')
    excluded, exclusions = [], {}
    for rel in ['backend/validation/completion-20261105T230416/manifest.json',
                'backend/validation/expanded-geography-20261106T163100Z/development-manifest.json']:
        p = ROOT/rel
        exclusions[rel] = sha(p.read_bytes())
        excluded.extend(s['centre'] for s in json.loads(p.read_text())['samples'])
    with zipfile.ZipFile(archive) as z:
        entries = [n for n in z.namelist() if n.startswith('Experts/') and n.endswith('.tif')]
        names = {Path(n).stem: n for n in entries}
        if len(names) != len(entries):
            raise ValueError('Duplicate label identifiers')
    rows = json.loads(metadata.read_text())
    chosen, counts = select(rows, names, excluded)
    protocol = {
        'frozen_at': datetime.now(timezone.utc).isoformat(), 'seed': SEED,
        'stage': 'development only; no final-test selection or labels',
        'source': 'https://doi.org/10.1594/PANGAEA.933475', 'license': 'CC-BY-4.0',
        'attribution': 'Dynamic World Project, National Geographic Society, Google and World Resources Institute; funded in part by Gordon and Betty Moore Foundation.',
        'script_sha256': sha(Path(__file__).read_bytes()),
        'metadata_sha256': sha(metadata.read_bytes()), 'archive_sha256': sha(archive.read_bytes()),
        'excluded_manifests': exclusions,
        'selection': 'Experts only; >=5% built stratum first, otherwise dominant grouped land class; metadata clouds<=5%; sorted SHA256 seed+ID; tile hash mod5=0 validation; otherwise train; 12 validation and 32 training per stratum; every selected centre and prior manifest centre separated by >=100km; no replacement after imagery or model outcomes.',
        'raster': 'Central 256x256 crop at native 10m label grid; retrieve six S2 L2A bands, SCL and dataMask in exact native CRS/transform for labelled acquisition within 15 minutes; verify contributing tile/date. No label-dependent cropping.',
        'class_mapping': {'0': 255, '1': 3, '2': 2, '3': 0, '4': 255, '5': 0, '6': 2, '7': 1, '8': 0, '9': 0, '10': 255},
        'mask': 'SCL4/5/6/7 and dataMask and finite inputs and labels1/2/3/5/6/7/8/9; flooded vegetation excluded a priori because woody/herbaceous ambiguous; clouds/unmarked ignored.',
        'support': {'train_pixels_per_class': 100000, 'validation_pixels_per_class': 20000, 'regions_per_class': 8,
                    'minimum_train_chips': 100, 'minimum_validation_chips': 36},
        'candidates': 'One compact U-Net from scratch with existing 60-epoch training recipe; checkpoints20/40/60; select maximum validation mIoU then balanced accuracy. Compare preserved production and prior LCN model on equivalent pixels. Detailed training script must be hashed before fitting.',
        'gates': {'pixel_accuracy': .70, 'mean_iou': .50, 'balanced_accuracy': .60, 'every_class_iou': .25},
        'metrics': 'Accuracy, mIoU, balanced accuracy, macroF1, per-class precision/recall/IoU/confusion, per-region and stratum, region bootstrap95%, exclusions, CPU latency and RSS.',
        'request_limits': 'One request per sample, at most 176; concurrency1; 60s request timeout, no automatic processing retry. Stop on authentication/quota failure. One training-sample feasibility request first.',
        'limitations': ['Deliberately class-stratified development sample; accuracy is not a global population estimate.',
                       'Expert training annotations are single-rater and may be incomplete; frozen confidence threshold cannot be inferred.',
                       'Four grouped classes cannot validate separate buildings/roads. Flooded vegetation is not validated.',
                       'Prior original ONNX upstream membership remains unknown. DW model itself cannot be evaluated independently on its own training tiles.',
                       'Pilot geographic exclusion must be additionally checked against stored pilot coordinates before acquiring full data.'],
    }
    write(out/'protocol.json', protocol)
    minimum = min(distance(a['centre'], b['centre']) for i, a in enumerate(chosen) for b in chosen[i+1:])
    write(out/'development-manifest.json', {'protocol_sha256': sha((out/'protocol.json').read_bytes()),
          'samples': chosen, 'counts': counts, 'minimum_selected_distance_km': minimum,
          'minimum_previous_distance_km': min(distance(s['centre'], p) for s in chosen for p in excluded),
          'final_test_opened': False})
    print(json.dumps({'selected': len(chosen), 'counts': counts, 'minimum_distance_km': minimum}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    main(parser.parse_args().output)
