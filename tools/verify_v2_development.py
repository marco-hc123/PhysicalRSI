"""Verify the closed v2 development rounds against the published native evidence."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/v2_development_20261206'


def rows(name):
    with (DATA / name).open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    m = json.loads((ROOT / 'provenance/v2-dev-20261206.json').read_text())
    for p, rec in m['members'].items():
        assert digest((ROOT / p).read_bytes()) == rec['sha256'], p
    receipts = {}
    for line in (DATA / 'native-receipts.jsonl').read_text().splitlines():
        rec = json.loads(line)
        assert digest(rec['raw'].encode()) == rec['sha256']
        receipts[rec['sha256']] = next(iter(json.loads(rec['raw'])['details'].values()))
    groups = defaultdict(list)
    episodes = rows('episodes.csv')
    assert len({r['id'] for r in episodes}) == len(episodes)
    assert Counter(r['status'] for r in episodes) == {'valid': 635, 'technical_missing': 5}
    for r in episodes:
        assert r['cohort'] == 'dev' and '/V2_Transfer/round4/' not in r['source']
        if r['status'] == 'technical_missing':
            assert not r['score'] and not r['native_sha256']
            continue
        v = receipts[r['native_sha256']]
        assert abs(float(r['score']) - 100 * v['score']) < 1e-7
        assert (r['success'] == 'True') == v['success']
        assert digest((ROOT / r['code']).read_bytes()) == r['source_sha256']
        groups[r['task'], r['source']].append(r)
    selections = rows('rounds.csv')
    decisions = {(r['task'], r['arm'], r['round']) for r in rows('candidate-decisions.csv')}
    assert len(selections) == 27 and len(decisions) == m['completed_selections'] == 24
    assert decisions == {(r['task'], r['arm'], r['round']) for r in selections if r['arm'] != 'P0'}
    assert sorted(r['round'] for r in selections if r['arm']=='V2_Transfer') == ['1','2','3']
    for r in selections:
        cases = groups[r['task'], r['source']]
        assert len(cases) == len({c['layout_sha256'] for c in cases}) == int(r['valid']) == 10
        assert all(c['code'] == r['code'] for c in cases)
        assert sum(float(c['score']) for c in cases)/10 == float(r['mean'])
        assert sum(c['success']=='True' for c in cases) == int(r['success'])
    print('Verified 3 baselines, 24 completed selections and 635 valid development results.')


if __name__ == '__main__':
    verify()
