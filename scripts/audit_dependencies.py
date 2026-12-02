"""Audit installed packages, including upstream releases for official CPU wheels."""
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def audit(arguments):
    result = subprocess.run([sys.executable, '-m', 'pip_audit', '--format', 'json', '--progress-spinner', 'off', *arguments], capture_output=True, text=True)
    try:
        report = json.loads(result.stdout)
    except ValueError:
        print(result.stderr or 'Dependency audit did not return a report.', file=sys.stderr)
        return None
    vulnerable = [package for package in report['dependencies'] if package.get('vulns')]
    if result.returncode or vulnerable:
        print('Dependency audit failed:', ', '.join(package['name'] for package in vulnerable), file=sys.stderr)
        return None
    return report


def main():
    report = audit(['--path', sysconfig.get_path('purelib')])
    if report is None:
        return 1
    skipped = [package for package in report['dependencies'] if package.get('skip_reason')]
    upstream = []
    for package in skipped:
        name = package['name']
        version = metadata.version(name)
        if name not in {'torch', 'torchvision'} or not version.endswith('+cpu'):
            print(f'Unaudited dependency requires investigation: {name}', file=sys.stderr)
            return 1
        upstream.append(f'{name}=={version.removesuffix("+cpu")}')
    if upstream:
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / 'cpu-upstream.txt'
            requirements.write_text('\n'.join(upstream) + '\n', encoding='utf-8')
            cpu_report = audit(['-r', str(requirements), '--no-deps', '--disable-pip'])
            if cpu_report is None or any(item.get('skip_reason') for item in cpu_report['dependencies']):
                return 1
        print('Official CPU wheels checked using their corresponding upstream release versions.')
    print(f'No known vulnerabilities reported across {len(report["dependencies"])} installed packages; no unexplained audit skips.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
