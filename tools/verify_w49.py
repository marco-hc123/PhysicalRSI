"""Recompute the completed December 2–3 results from published native receipts."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from math import isclose
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/feedback_modalities_20261203'


def rows(name):
    with (DATA / name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    manifest = json.loads((ROOT / 'provenance/w49-completed-20261203.json').read_text())
    for path, record in manifest['members'].items():
        assert digest((ROOT / path).read_bytes()) == record['sha256'], path
    receipts = {}
    for line in (DATA / 'native-receipts.jsonl').read_text().splitlines():
        rec = json.loads(line)
        assert digest(rec['raw'].encode()) == rec['sha256']
        receipts[rec['sha256']] = next(iter(json.loads(rec['raw'])['details'].values()))
    codes = {r['source_sha256']: r['repository_path'] for r in rows('loaded-code.csv')}
    for h, path in codes.items():
        assert digest((ROOT / path).read_bytes()) == h, path
    episodes = rows('episodes.csv')
    assert len(set(r['id'] for r in episodes)) == len(episodes)
    counts = Counter((r['batch'],r['status'],r['reused']) for r in episodes)
    assert counts == {('57','valid','False'):181, ('58','valid','False'):118,
                      ('58','technical_missing','False'):1, ('58','valid','True'):74}
    for r in episodes:
        if r['status'] == 'technical_missing':
            assert not r['score'] and not r['native_sha256']
            continue
        v = receipts[r['native_sha256']]
        assert r['source_sha256'] in codes
        assert isclose(100*v['score'], float(r['score'])) and v['success'] == (r['success']=='True')
    groups = defaultdict(list)
    diffs = defaultdict(list)
    layouts = rows('layouts.csv')
    assert len({(r['task'],r['cohort'],r['layout']) for r in layouts}) == len(layouts) == 59
    for r in layouts:
        for arm in ('P0','A','B','C','D'):
            val = r[arm+'_score']
            if val:
                v = receipts[r[arm+'_native_sha256']]
                assert isclose(100*v['score'],float(val)) and v['success'] == (r[arm+'_success']=='True')
                groups[r['task'],r['cohort'],arm].append(v)
        if r['D_score'] and r['A_score']:
            diffs[r['task'],r['cohort']].append(float(r['D_score'])-float(r['A_score']))
    scores = rows('scores.csv')
    assert len(scores)==len(groups)==20
    for r in scores:
        values = groups[r['task'],r['cohort'],r['arm']]
        assert len(values)==int(r['n_valid']) and sum(v['success'] for v in values)==int(r['success'])
        assert isclose(100*sum(v['score'] for v in values)/len(values),float(r['mean']))
    for r in rows('paired-effects.csv'):
        if r['comparison']=='frames_at_no_funnel_D_minus_A':
            values = diffs[r['task'],r['cohort']]
            assert len(values)==int(r['n']) and isclose(sum(values)/len(values),float(r['delta']))
    print('299 new valid episodes, 1 missing, 74 reused controls. Verified 20 groups across 59 layouts.')


if __name__ == '__main__':
    verify()
