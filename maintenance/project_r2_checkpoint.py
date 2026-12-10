"""Checkpoint-only worker: no application writes, model scoring or notifications."""
from common.project_db import current_runtime


def main():
    if current_runtime() is None:
        raise RuntimeError('Checkpoint worker requires the prepared R2 writer')
    from maintenance.project_r2_health import main as health_check
    health_check()
    print('Restored current project head; verifying a fresh checkpoint next',flush=True)


if __name__ == '__main__':
    main()
