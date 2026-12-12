"""Paired comparisons on fixed local copies. No variant content in the result."""
import argparse
import datetime
import gc
import io
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import types
from contextlib import redirect_stderr, redirect_stdout

from measure import machine, peak, sha

clock = time.perf_counter
cpu = time.process_time
exe = sys.executable


def workload(name):
    src = 'w' if name == 'w29' else name
    tape = Path(name + '.txt').resolve()
    spec = json.loads(Path('routes.json').read_bytes())[src]
    files = {f.as_posix(): sha(f.read_bytes()) for f in Path(src).rglob('*') if f.is_file()}
    digest = sha(json.dumps(files, sort_keys=True, separators=(',', ':')).encode())
    if digest != spec['files_sha256'] or sha(tape.read_bytes()) != spec[
        'short_tape_sha256' if name == 'w29' else 'tape_sha256'
    ]:
        raise ValueError('Changed game or tape: ' + name)
    return src, ['--inputs', str(tape), '--seed', '12345' if src == 'w' else '350',
                 '--no-wait', '--columns', '80', '--renderer', 'stream', '--color', 'never',
                 *(['--entry', 'DM_PREPARE'] if name == 'raster' else [])]


def summary(times):
    med = statistics.median
    return dict(median=med(times), min=min(times), max=max(times),
                mad=med(abs(x - med(times)) for x in times))


def compare(left, right):
    ratios = [b / a for a, b in zip(left, right, strict=True)]
    rng = random.Random(350)
    samples = sorted(statistics.median(rng.choices(ratios, k=len(ratios))) for _ in range(20000))
    return dict(before=summary(left), after=summary(right), ratios=ratios,
                improvement_pct=100 * (1 - statistics.median(ratios)),
                ratio_ci95=[samples[500], samples[19499]])


def check_exit(name, rc, stderr):
    if name in ('w', 'w29'):
        if rc == 1 and '02aメインメニュー.ERB:196: E_INPUT_EOF:' in stderr:
            return
    elif not rc:
        return
    raise RuntimeError(f'Unexpected {name} exit {rc}, inspect the private fixture')


def direct(engine, name):
    src, args = workload(name)
    with tempfile.TemporaryDirectory(dir='.') as td:
        game = Path(td).resolve() / 'game'
        shutil.copytree(src, game)
        start = clock()
        p = subprocess.run([exe, '-B', engine, str(game), *args], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=600)
        elapsed = clock() - start
        check_exit(name, p.returncode, p.stderr.decode('utf8', 'replace'))
        return dict(wall=elapsed, stdout=sha(p.stdout.replace(os.linesep.encode(), b'\n')),
                    rc=p.returncode)


def clock_control():
    # Only ERB GETTIME and save-time injection points used by the 3.1 benchmark.
    # Do not change the host monotonic or process clock.
    from pyemuera import autosave, save_menu, builtins, compat1824, expression_commands, commands

    class Frozen(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2020, 1, 2, 3, 4, 5, tzinfo=tz)

    for module in (autosave, save_menu, builtins, compat1824, expression_commands, commands):
        module.datetime = types.SimpleNamespace(datetime=Frozen)


def observe(engine, name, count):
    src, args = workload(name)
    sys.path.insert(0, str(Path(engine).resolve()))
    from pyemuera import cli
    if src == 'w':
        clock_control()
    if not Path(cli.__file__).resolve().is_relative_to(Path(engine).resolve()):
        raise RuntimeError('Unexpected CLI origin')
    original = cli.Console.input

    def read(console, *a, **kw):
        start = clock()
        try:
            return original(console, *a, **kw)
        finally:
            bounds.append((start, clock()))

    class Measured(cli.VM):
        def run(self, *a, **kw):
            start = clock(), cpu()
            row['startup'] = start[0] - launch
            try:
                return super().run(*a, **kw)
            finally:
                row.update(vm=clock()-start[0], vm_cpu=cpu()-start[1], steps=self.steps)
                row['response'] = [a-b for (a, _), (_, b) in zip(bounds[1:], bounds)]

    cli.Console.input = read
    cli.VM = Measured
    results = []
    # Separate receipt after timed runs, so session capture never affects VM timings.
    for idx in range(count + 1):
        with tempfile.TemporaryDirectory(dir='.') as td:
            game = Path(td).resolve() / 'game'
            shutil.copytree(src, game)
            journal = game.parent / 'receipt.json'
            call = [str(game), *args]
            if idx == count:
                call.extend(['--session-report', str(journal)])
            bounds, row = [], {}
            out, err = io.StringIO(), io.StringIO()
            gc.collect()
            with redirect_stdout(out), redirect_stderr(err):
                launch, tick = clock(), cpu()
                rc = cli.main(call)
                row.update(cli=clock()-launch, cpu=cpu()-tick)
            check_exit(name, rc, err.getvalue())
            row.update(peak=peak(), stdout=sha(out.getvalue().encode()), rc=rc)
            if idx < count:
                results.append(row)
                continue
            j = json.loads(journal.read_bytes())
            receipt = {k: j[k] for k in ('steps', 'outcome', 'input_responses', 'wait_instructions',
                                          'sources_sha256', 'function_entries', 'executed_commands')}
            for k in ('function_entries', 'executed_commands'):
                receipt[k] = sha(json.dumps(receipt[k], sort_keys=True).encode())
            receipt.update({k: v for k, v in j['final_state'].items() if k.endswith('sha256')})
            receipt['error'] = {k: (j['error'] or {}).get(k) for k in ('code', 'line', 'file')}
            receipt['stdout'] = row['stdout']
            receipt['saves'] = {p.relative_to(game).as_posix(): sha(p.read_bytes())
                                for p in (game / '.pyemuera').rglob('*') if p.is_file()}
            if src == 'w' and (j['outcome'], j['input_responses'], j['steps']) != (
                'input_exhausted', 29 if name == 'w29' else 81, 4371801 if name == 'w29' else 6068006
            ):
                raise RuntimeError('Replay stopped at the wrong boundary')
            if any(r['steps'] != j['steps'] or r['stdout'] != row['stdout'] for r in results):
                raise RuntimeError('Instrumented and regular runs disagree')
    return dict(series=results, receipt=receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('routes', nargs='+')
    parser.add_argument('--pairs', type=int, default=3)
    parser.add_argument('--inside', type=int, default=0)
    opts = parser.parse_args()
    if opts.pairs < 0 or opts.inside < 0 or not (opts.pairs or opts.inside):
        parser.error('need pairs or VM observations')
    if os.environ.get('PYTHONHASHSEED') != '350' or os.environ.get('PYTHONUTF8') != '1':
        parser.error('set PYTHONHASHSEED=350 and PYTHONUTF8=1')
    engines = [str(opts.before.resolve()), str(opts.after.resolve())]
    dest = opts.destination
    dest.mkdir(exist_ok=False)
    data = dict(platform=platform.platform(), cpu_ram=machine(), python=sys.version,
                implementation=sys.implementation.name, python_sha256=sha(Path(exe).read_bytes()),
                engines=[sha(Path(e).read_bytes()) for e in engines], start=time.time(),
                driver=sha(Path(__file__).read_bytes()), routes_sha256=sha(Path('routes.json').read_bytes()))
    (dest / 'env.json').write_text(json.dumps(data, indent=2))
    for name in opts.routes:
        workload(name)
        rows = []
        report = dict(pairs=rows)
        if opts.pairs:
            for i in range(opts.pairs + 1):
                order = [1, 0] if i % 2 == 0 else [0, 1]
                pair = {'order': order, 'excluded': not i}
                for k in order:
                    pair[str(k)] = direct(engines[k], name)
                if name not in ('w', 'w29') and pair['0']['stdout'] != pair['1']['stdout']:
                    raise RuntimeError('Output mismatch ' + name)
                rows.append(pair)
                (dest / (name+'.json')).write_text(json.dumps(report, indent=2))
                print(name, i, *(round(pair[str(k)]['wall'], 4) for k in (0, 1)), flush=True)
            report['comparison'] = compare(*([p[k]['wall'] for p in rows[1:]] for k in ('0','1')))
        if opts.inside:
            obs = report['observations'] = []
            for engine in engines:
                raw = subprocess.check_output([exe, '-B', __file__, 'inside', engine, name,
                                               str(opts.inside)], timeout=1800)
                obs.append(json.loads(raw))
                (dest / (name+'.json')).write_text(json.dumps(report, indent=2))
            if obs[0]['receipt'] != obs[1]['receipt']:
                raise RuntimeError('State mismatch ' + name)
            if name not in ('w','w29') and any(p['0']['stdout'] != obs[0]['receipt']['stdout'] for p in rows):
                raise RuntimeError('Direct and observation output mismatch')
        (dest / (name+'.json')).write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    if sys.argv[1] == 'inside':
        print(json.dumps(observe(sys.argv[2], sys.argv[3], int(sys.argv[4]))))
    else:
        main()
