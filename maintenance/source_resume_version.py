"""Pin a paused source cycle to a reviewed ancestor of the triggering main commit."""
import os
import re
import subprocess


def resolve(requested, current, cycle, *, check=subprocess.run):
    if not re.fullmatch(r'[0-9a-f]{40}', current):
        raise ValueError('Invalid triggering commit')
    if not requested:
        return current
    if not cycle or not re.fullmatch(r'[0-9a-f]{40}', requested):
        raise ValueError('A pinned source version requires a cycle and full commit hash')
    check(['git', 'merge-base', '--is-ancestor', requested, current], check=True,
          capture_output=True, timeout=30)
    return requested


def main():
    if os.environ.get('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Source resumes require main')
    sha = resolve(os.getenv('REQUESTED_SOURCE_SHA', ''), os.environ['GITHUB_SHA'],
                  os.getenv('REQUESTED_CYCLE_ID', ''))
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('sha=' + sha + '\n')


if __name__ == '__main__':
    main()
