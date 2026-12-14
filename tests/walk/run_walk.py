"""Browser walk of StudioOS on a throwaway local server with a made-up firm.

Starts uvicorn on a fresh SQLite file, seeds the fictional firm from sim/generate.py
and sim/bootstrap.py, then drives Chromium through every screen. Nothing here
touches real data: the server refuses to run unless it is marked test, and the
seed uses only generated names and amounts.

Usage: python tests/walk/run_walk.py --out walk-output [--mode explore|records|explore,records] [--no-browser]

With more than one mode, each writes into its own subfolder of --out (walk-output/explore, walk-output/records), in
the order given, against the same seeded server.
"""
import traceback
import argparse, json, os, shutil, subprocess, sys, time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
PORT = 8765
OWNER_PASSWORD = 'FictionalOwnerLoginPassword2026'


def server_env(work):
    env = dict(os.environ)
    env.update({
        'STUDIOOS_ENV': 'test', 'DATABASE_URL': f'sqlite:///{work}/walk.db',
        'STUDIOOS_ADMIN_USERNAME': 'admin', 'STUDIOOS_ADMIN_PASSWORD': OWNER_PASSWORD,
        'STUDIOOS_PROVIDER': 'demo', 'STUDIOOS_SCHEDULER': 'off',
        'FILES_PATH': f'{work}/files', 'BACKUP_PATH': f'{work}/backups', 'OFFSITE_PATH': f'{work}/backups2',
    })
    for name in ('files', 'backups', 'backups2'):
        Path(work, name).mkdir(parents=True, exist_ok=True)
    return env


def start_server(work):
    log = open(Path(work, 'server.log'), 'w')
    proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'studioos.main:app', '--port', str(PORT)],
                            cwd=ROOT, env=server_env(work), stdout=log, stderr=subprocess.STDOUT)
    for _ in range(120):
        try:
            if httpx.get(f'http://127.0.0.1:{PORT}/health', timeout=2).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit('Server did not start; see server.log')


def seed(work):
    plan = Path(work, 'plan')
    subprocess.run([sys.executable, 'sim/generate.py', '--out', str(plan)], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, 'sim/bootstrap.py', '--url', f'http://127.0.0.1:{PORT}',
                    '--plan', str(plan / 'plan.json'), '--out', str(Path(work, 'boot'))], cwd=ROOT, check=True)
    sys.path.insert(0, str(Path(__file__).parent))
    import seed_extra
    return seed_extra.run(f'http://127.0.0.1:{PORT}', Path(work, 'boot'))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default='walk-output')
    p.add_argument('--mode', default='explore')
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args()
    out = Path(args.out).resolve()
    work = out / 'server'
    if out.exists():
        shutil.rmtree(out)
    work.mkdir(parents=True)
    proc = start_server(work)
    failed = []
    try:
        extra = seed(work)
        Path(out, 'seed.json').write_text(json.dumps(extra, indent=2))
        if not args.no_browser:
            sys.path.insert(0, str(Path(__file__).parent))
            import explore
            modes = [m.strip() for m in args.mode.split(',') if m.strip()]
            for mode in modes:
                try:
                    explore.run(f'http://127.0.0.1:{PORT}', out / mode if len(modes) > 1 else out, mode)
                except Exception as error:   # one mode failing still lets the next one run
                    print(f'walk mode {mode} failed: {error}')
                    Path(out, f'{mode}-error.txt').write_text(traceback.format_exc())
                    failed.append(mode)
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    for junk in ('walk.db', 'files', 'backups', 'backups2'):
        target = work / junk
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()
    if failed:
        raise SystemExit(f'walk modes failed: {", ".join(failed)}')


if __name__ == '__main__':
    main()
