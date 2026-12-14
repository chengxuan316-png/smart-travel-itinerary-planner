"""Offline readiness check. Default mode hashes but never parses the sealed file."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EVAL = HERE.parent
ROOT = EVAL.parent
TAG = 'v11pre3'
BASE = 'ac2f08d08da514bc252333501323143063374c24'
RAW = HERE/'questions.raw.json'
AGENT = HERE/'agent.jsonl'
RETRIEVAL = HERE/'retrieval.jsonl'


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_seal():
    for manifest in ('protocol.sha256', 'questions.raw.sha256'):
        frozen = git('show', BASE + ':evaluation/blind3/' + manifest)
        require((HERE/manifest).read_text().strip() == frozen, 'Manifest differs: ' + manifest)
        for line in frozen.splitlines():
            expected, name = line.split()
            require(digest(HERE/name) == expected, 'Digest mismatch: ' + name)
    print('Protocol, brief, analysis plan and raw hash OK')


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def regressions(tag=TAG):
    """Check complete case x run/config grids. Failed attempts still count as observations."""
    missing = []
    for split in ('dev', 'holdout', 'blind', 'blind2'):
        blind = split.startswith('blind')
        for agent in (False, True):
            directory = EVAL/(split if blind else ('agent_v2' if agent else 'retrieval'))
            task = 'agent' if agent else 'retrieval'
            cases = lines(directory/((task if blind else split) + '.jsonl'))
            stem = ('results-' + (task + '-' if blind else '') + split)
            if split == 'blind2' and agent:
                directory, stem = EVAL/'ablation', 'results-blind2'
            path = directory/f'{stem}-{tag}.jsonl'
            if not path.is_file():
                missing.append(str(path.relative_to(EVAL)))
                continue
            results = lines(path)
            axis = 'run' if agent else 'config'
            values = (1, 2, 3) if agent else (
                'vector', 'hybrid', 'rerank', 'rerank+rewrite', 'rerank+filter', 'full', 'full+coverage')
            expected = Counter((q['id'], val) for q in cases for val in values)
            actual = Counter((r['case'], r[axis]) for r in results)
            require(expected == actual, 'Incomplete or duplicate results: ' + path.name)
            if split == 'blind2' and agent:
                require(all(r['config'] == 'D' for r in results), 'Expected D regression')
            print(f'{split} {task} {len(results)} observations OK')
    return missing


def validate_labels(raw, agents, facts, doc_ids):
    for originals, rows in [(raw['agent'], agents), (raw['facts'], facts)]:
        require(len(originals) == len(rows) == len({r['id'] for r in rows}) == 48,
                'Expected 48 distinct IDs per set')
        require(Counter(r['persona'] for r in rows) == Counter({k: 6 for k in range(1, 9)}),
                'Expected 6 rows for each of 8 personas')
    require(Counter((q['persona'], q['message'], q['context'], q['intent']) for q in raw['agent']) ==
            Counter((q['persona'], q['message'], q['context'], q['intent']) for q in agents),
            'Assistant inputs changed')
    require(Counter((q['persona'], q['question']) for q in raw['facts']) ==
            Counter((q['persona'], q['query']) for q in facts), 'Retrieval inputs changed')
    for row in facts:
        refs = row['relevant']
        require(row.get('kind') and isinstance(refs, list) and len(refs) == len(set(refs))
                and set(refs) <= doc_ids, 'Invalid reference or kind: ' + row['id'])
    for row in agents:
        require(row.get('expect') in {'answer', 'refuse', 'partial'}, 'Invalid expectation')
        re.compile(row.get('contains', ''))


def freeze():
    paths = ['backend/app', 'knowledge', 'deploy', 'evaluation/agent_v2/run.py',
             'evaluation/agent_v2/currency.py', 'evaluation/ablation/run.py', 'evaluation/run.py',
             'evaluation/retrieval/run.py', 'evaluation/blind3/prepare.py']
    require(not git('diff', 'HEAD', '--', *paths), 'Commit runtime and evaluator before freezing')
    require((HERE/'LABELING.md').is_file(), 'Missing labeling notes')
    raw = json.loads(RAW.read_text())
    agents = lines(AGENT)
    docs = json.loads((ROOT/'backend/app/tokyo.json').read_text())['docs']
    validate_labels(raw, agents, lines(RETRIEVAL), {d['id'] for d in docs})
    sys.path.insert(0, str(EVAL/'agent_v2'))
    import run as judge
    for row in agents:
        req = judge.request(row)
        for key in ('tool', 'also', 'forbid'):
            require(key not in row or row[key] in judge.TOOLS, 'Unknown tool: ' + row['id'])
        for check in row.get('checks', []):
            require(check in judge.CHECKS if isinstance(check, str) else set(check) <= set(judge.PARAM_CHECKS),
                    'Unknown check: ' + row['id'])
        changes = row.get('changes', {})
        require(set(changes) <= set(req.plan.model_dump()), 'Unknown plan field')
        type(req.plan).model_validate({**req.plan.model_dump(), **changes})
    outputs = {p.with_suffix('.sha256'): digest(p) + '  ' + p.name for p in [AGENT, RETRIEVAL]}
    outputs[HERE/'evaluation.commit'] = git('rev-parse', 'HEAD')
    require(not any(p.exists() for p in outputs), 'Freeze already exists or incomplete')
    for target, text in outputs.items():
        with target.open('x') as f:
            print(text, file=f)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--freeze-labels', action='store_true')
    args = parser.parse_args()
    verify_seal()
    require(not git('diff', '--name-only', BASE, '--', 'backend/app', 'knowledge', 'deploy'),
            'Runtime changed. Reconcile regression provenance before labeling.')
    missing = regressions()
    if missing:
        print('Outstanding:', ', '.join(missing))
        sys.exit(2)
    print('Regression grids complete. Review the regression reports before labeling.')
    if args.freeze_labels:
        freeze()
