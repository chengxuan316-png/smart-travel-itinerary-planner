"""Choose the reranker's abstention threshold from recorded logits, not by hand.

    python3 evaluation/retrieval/threshold.py --tag scores

Reads the `reranked` candidates (id, logit) that `run.py` records for the `full`
configuration, replays the threshold over a grid, and picks it on the author-written
sets (dev + holdout). The blind set is reported beside it but never used to choose:
it is already a regression set, and choosing on it would only make that clearer.

The rule: the highest threshold that, on dev + holdout, empties no answerable question and
keeps Recall@5 within 0.01 of the current threshold's. Both author-written sets already
abstain 8/8, so "most abstentions" there cannot choose; the highest safe threshold gives
the most margin against questions they do not contain.
"""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(split, tag):
    cases = HERE.parent / 'blind' / 'retrieval.jsonl' if split == 'blind' else HERE / f'{split}.jsonl'
    results = (HERE.parent / 'blind' / f'results-retrieval-blind-{tag}.jsonl' if split == 'blind'
               else HERE / f'results-{split}-{tag}.jsonl')
    rows = {json.loads(l)['id']: json.loads(l) for l in cases.read_text().splitlines() if l.strip()}
    full = [json.loads(l) for l in results.read_text().splitlines() if json.loads(l)['config'] == 'full']
    return [(rows[r['case']], r) for r in full]


def score(pairs, threshold):
    """(recall@5 over answerable, correct abstentions, answerable questions emptied)."""
    recall, abstained, emptied, answerable = 0.0, 0, 0, 0
    for case, run in pairs:
        kept = [k for k, logit in run['reranked'] if logit >= threshold]
        # Passages placed ahead regardless of score (dated notices) stay.
        kept = [k for k in run['ids'] if k not in dict(run['reranked'])] + kept
        if case['relevant']:
            answerable += 1
            recall += len(set(kept[:5]) & set(case['relevant'])) / len(case['relevant'])
            emptied += not kept
        else:
            abstained += not kept
    return recall / max(answerable, 1), abstained, emptied


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tag', required=True)
    args = parser.parse_args()
    splits = {s: load(s, args.tag) for s in ('dev', 'holdout', 'blind')}
    if not any(run.get('reranked') for pairs in splits.values() for _, run in pairs):
        raise SystemExit('No reranked logits in these results: run retrieval/run.py with a build that records them.')
    choose = splits['dev'] + splits['holdout']
    abstain_total = sum(not c['relevant'] for c, _ in choose)
    grid = [x / 4 for x in range(-24, 13)]          # -6.0 .. 3.0
    print('| 阈值 | dev+holdout Recall@5 | 拒答 | 误拒 | 盲测 Recall@5 | 盲测拒答 | 盲测误拒 |')
    print('|---|---|---|---|---|---|---|')
    base, _, _ = score(choose, -3.0)
    best = None
    for t in grid:
        r, a, e = score(choose, t)
        br, ba, be = score(splits['blind'], t)
        print(f'| {t:+.2f} | {r:.3f} | {a}/{abstain_total} | {e} | {br:.3f} | {ba}/11 | {be} |')
        if e == 0 and r >= base - 0.01:
            best = t
    print(f'\n当前阈值 -3.00 的 dev+holdout Recall@5 = {base:.3f}')
    print(f'选定阈值（只看 dev+holdout）：{best:+.2f}')


if __name__ == '__main__':
    main()
