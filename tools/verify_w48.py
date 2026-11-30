"""Check the public stage decks and W48 original scores without a simulator."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/feedback_code_20261129'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    manifest = json.loads((ROOT / 'provenance/w48-20261129.json').read_text())
    for name, member in manifest['members'].items():
        require(digest((ROOT / name).read_bytes()) == member['sha256'], name)
        if member['transformation'] == 'original bytes':
            require(member['sha256'] == member['source_sha256'], name)
    require(sum(n.endswith('.pptx') for n in manifest['members']) == 5, 'stage decks')

    ids = set()
    counts = Counter()
    missing = Counter()
    heldout = {}
    for line in (DATA / 'episodes.jsonl').read_text().splitlines():
        r = json.loads(line)
        require(r['id'] not in ids, r['id'])
        ids.add(r['id'])
        if r['batch'] == '57' and r['phase'] == 'heldout':
            key = r['task'], r['layout'], r['variant'].split('/')[0]
            require(key not in heldout, key)
            heldout[key] = r
        if r['status'] == 'technical_missing':
            require(r['native_utf8'] is None and r['score'] is None, r['id'])
            missing[r['batch']] += 1
            continue
        require(r['status'] == 'valid', r['id'])
        raw = r['native_utf8'].encode()
        require(digest(raw) == r['native_sha256'], r['id'])
        detail = next(iter(json.loads(raw)['details'].values()))
        require(abs(detail['score'] * 100 - r['score']) < 1e-7 and detail['success'] == r['success'], r['id'])
        counts[r['batch']] += 1
    require(counts == dict(zip(map(str, range(51, 58)), (86, 157, 78, 62, 65, 1, 233))), counts)
    require(missing == {'52': 4, '57': 2} and len(ids) == 688, missing)

    matched = set()
    winners = Counter()
    with (DATA / 'heldout.csv').open(encoding='utf-8-sig', newline='') as f:
        for pair in csv.DictReader(f):
            for group in ('P0', 'A', 'B', 'C'):
                key = pair['task'], pair['layout'], group
                require(key not in matched, key)
                matched.add(key)
                r = heldout[key]
                require(r['layout_sha256'] == pair['sha256'] and r['status'] == pair[group + '_status'], key)
                if r['status'] == 'valid':
                    require(abs(float(pair[group + '_score']) - r['score']) < 1e-7, key)
                    require(r['native_sha256'] == pair[group + '_native_sha256'], key)
                    require(pair[group + '_success'] == str(r['success']), key)
                    winners[pair['task'], group] += int(r['success'])
    require(matched == heldout.keys() and len(matched) == 120, 'paired cohorts')
    require(winners['classify_objects', 'C'] == 6 and winners['stack_bowls', 'C'] == 9, 'C holdout success')
    print('5 original decks verified; 688 unique slots, 682 valid scores, 6 missing; both 15-layout holdout tables verified.')


if __name__ == '__main__':
    verify()
