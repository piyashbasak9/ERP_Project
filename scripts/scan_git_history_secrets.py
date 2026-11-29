import json
import shutil
import subprocess  # nosec B404 - fixed-argument local scanner and Git invocations
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which('git')


def detect_secrets_command():
    local_executable = ROOT / '.venv' / 'bin' / 'detect-secrets'
    if local_executable.is_file():
        return str(local_executable)
    executable = shutil.which('detect-secrets')
    if executable:
        return executable
    raise RuntimeError('Install detect-secrets==1.5.0 before scanning history.')


def scan_tree(path):
    result = subprocess.run(  # nosec B603 - fixed executable and argument list
        [
            detect_secrets_command(),
            '--cores',
            '1',
            'scan',
            '--all-files',
            '--exclude-files',
            r'(^|/)\.secrets\.baseline$',
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'detect-secrets scan failed')
    return json.loads(result.stdout).get('results', {})


def main():
    if GIT is None:
        raise RuntimeError('Git is required for the history scan.')
    baseline_path = ROOT / '.secrets.baseline'
    if not baseline_path.is_file():
        print('Missing .secrets.baseline; scan the current worktree first.')
        return 2
    baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
    known_hashes = {
        finding['hashed_secret']
        for findings in baseline.get('results', {}).values()
        for finding in findings
    }
    commits = subprocess.run(  # nosec B603 - fixed Git operation in this repository
        [GIT, 'rev-list', 'HEAD'],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    unreviewed = set()

    with tempfile.TemporaryDirectory(prefix='erp-secret-history-') as temporary:
        for commit in commits:
            archive = subprocess.Popen(  # nosec B603 - commit hash comes from Git
                [GIT, 'archive', '--format=tar', commit],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                with tarfile.open(fileobj=archive.stdout, mode='r|') as snapshot:
                    snapshot.extractall(temporary, filter='data')
                stderr = archive.stderr.read()
                if archive.wait():
                    raise RuntimeError(stderr.decode(errors='replace').strip())
                for filename, findings in scan_tree(Path(temporary)).items():
                    for finding in findings:
                        if finding['hashed_secret'] not in known_hashes:
                            unreviewed.add(
                                (
                                    commit[:12],
                                    filename.removeprefix(temporary + '/'),
                                    finding['type'],
                                    finding['line_number'],
                                )
                            )
                for child in Path(temporary).iterdir():
                    if child.is_symlink() or not child.is_dir():
                        child.unlink()
                    else:
                        shutil.rmtree(child)
            finally:
                if archive.poll() is None:
                    archive.kill()
                    archive.wait()

    print(f'Scanned {len(commits)} commits on the current branch history.')
    if unreviewed:
        for commit, filename, detector, line in unreviewed:
            print(f'UNREVIEWED {commit} {filename}:{line} ({detector})')
        return 1
    print('No unbaselined findings in branch history.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
