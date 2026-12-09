#!/usr/bin/python3
"""Manage a single recoverable VPS deployment."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import uuid


STATE_DIR = Path('/var/lib/clash-proxy-rollback')
COMMAND = Path('/usr/local/sbin/clash-proxy-rollback')
UNIT_NAME = 'clash-proxy-rollback'
UNIT_DIR = Path('/etc/systemd/system')
TIMER = f'{UNIT_NAME}.timer'
SERVICE = f'{UNIT_NAME}.service'
SNAPSHOT = 'snapshot'
TERMINAL = {'confirmed', 'rolled-back'}
LIVE = {'ready', 'verified'}


class RollbackError(Exception):
    """Report an operational failure without printing private paths."""


def systemctl(*arguments):
    """Run systemctl without publishing service output.

    Args:
        *arguments: Systemctl arguments.

    Returns:
        The completed subprocess.
    """
    return subprocess.run(['systemctl', *arguments], capture_output=True, text=True)


def boot_id():
    """Return the current Linux boot identifier."""
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def now():
    """Return elapsed time on this boot, including system suspend."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def sync_directory(path):
    """Flush a directory after creating or replacing entries.

    Args:
        path: Directory to flush.
    """
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def locked_state():
    """Serialize deployment state transitions across CLI and timer processes.

    Yields:
        The current deployment, or None before the first deployment.
    """
    with (STATE_DIR / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STATE_DIR / 'state.json'
        yield json.loads(path.read_text()) if path.exists() else None


def save(state):
    """Persist a deployment transition atomically.

    Args:
        state: Deployment state to write.
    """
    with (STATE_DIR / 'state.tmp').open('w') as output:
        json.dump(state, output)
        output.flush()
        os.fsync(output.fileno())
    (STATE_DIR / 'state.tmp').replace(STATE_DIR / 'state.json')
    sync_directory(STATE_DIR)


def validate_path(path):
    """Check that a restore target is a file under real, root-owned directories.

    Args:
        path: Explicit absolute target path.

    Returns:
        True if a file or symlink currently exists at the target.
    """
    protected = (STATE_DIR, COMMAND, UNIT_DIR / SERVICE, UNIT_DIR / TIMER,
                 UNIT_DIR / f'{SERVICE}.d', UNIT_DIR / f'{TIMER}.d')
    if not path.is_absolute() or '..' in path.parts or any(
        item == path or item in path.parents for item in protected
    ):
        raise RollbackError('Restore targets must be absolute files outside the rollback installation.')
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RollbackError('Restore targets require real, root-owned parent directories.')
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
        raise RollbackError('Restore targets must be regular files or symbolic links.')
    return True


def copy_file(source, target):
    """Copy a file or symlink with its owner, mode, and extended attributes.

    Args:
        source: Existing source file or symlink.
        target: New destination path.
    """
    subprocess.run(['cp', '-a', '--', str(source), str(target)], capture_output=True, check=True)
    if not target.is_symlink():
        with target.open('rb') as handle:
            os.fsync(handle.fileno())


def arm(args, previous):
    """Capture the declared pre-change files and start the confirmation window.

    Args:
        args: Restore targets, active services, and rollback window.
        previous: Current deployment, if any.
    """
    if previous and previous['phase'] not in TERMINAL:
        raise RollbackError('A deployment already awaits confirmation or recovery.')
    for check in ('is-enabled', 'is-active'):
        if systemctl(check, '--quiet', TIMER).returncode:
            raise RollbackError('The VPS rollback timer must be enabled and active before arming.')
    services = list(dict.fromkeys(args.service))
    for service in services:
        if not re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', service) or service.startswith(('-', UNIT_NAME)):
            raise RollbackError('Specify an application systemd service by its full unit name.')
        if systemctl('is-active', '--quiet', service).returncode:
            raise RollbackError('All declared services must be active before arming.')

    identifier = uuid.uuid4().hex
    snapshot = STATE_DIR / SNAPSHOT
    if snapshot.exists():
        shutil.rmtree(snapshot)
    snapshot.mkdir(mode=0o700)
    files = []
    for index, path in enumerate(dict.fromkeys(args.file)):
        present = validate_path(path)
        if present:
            copy_file(path, snapshot / str(index))
        files.append({'path': str(path), 'present': present})
    sync_directory(snapshot)
    save({'id': identifier, 'phase': 'armed', 'files': files, 'services': services,
          'boot': boot_id(), 'window': args.seconds, 'deadline': now() + args.seconds})
    print(identifier)


def expired(state):
    """Return whether a deployment has expired or survived a reboot.

    Args:
        state: Current deployment.
    """
    return state['boot'] != boot_id() or now() >= state['deadline']


def apply_unit(identifier):
    """Return the transient systemd service name for a deployment.

    Args:
        identifier: Deployment identifier.
    """
    return f'{UNIT_NAME}-apply-{identifier}.service'


def restore(state):
    """Stop deployment activity, restore files, and reload active services.

    Args:
        state: Expired deployment with its original file and service state.
    """
    state['phase'] = 'restoring'
    save(state)
    unit = apply_unit(state['id'])
    load_state = systemctl('show', '--property=LoadState', '--value', unit)
    if load_state.stdout.strip() != 'not-found':
        systemctl('stop', unit).check_returncode()
    snapshot = STATE_DIR / SNAPSHOT
    for index, record in enumerate(state['files']):
        path = Path(record['path'])
        validate_path(path)
        if not record['present']:
            path.unlink(missing_ok=True)
        else:
            with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
                replacement = Path(temporary) / 'restore'
                copy_file(snapshot / str(index), replacement)
                replacement.replace(path)
        sync_directory(path.parent)
    if state['services']:
        systemctl('daemon-reload').check_returncode()
        for service in state['services']:
            systemctl('restart', service).check_returncode()
            systemctl('is-active', '--quiet', service).check_returncode()
    state['phase'] = 'rolled-back'
    save(state)
    print('Deployment rolled back.', flush=True)


def run_apply(args):
    """Execute the deployment inside its killable systemd service.

    Args:
        args: Deployment identifier and command arguments.
    """
    unit = apply_unit(args.id)
    owner = systemctl('show', '--property=MainPID', '--value', unit)
    if owner.stdout.strip() != str(os.getpid()):
        raise RollbackError('Apply must run inside its managed systemd service.')
    with locked_state() as state:
        if not state or state['id'] != args.id or state['phase'] != 'armed' or expired(state):
            raise RollbackError('The deployment is no longer armed.')
        state['phase'] = 'applying'
        save(state)
    try:
        result = subprocess.run(args.command, check=False).returncode
    except OSError:
        result = 1
    with locked_state() as state:
        if result or expired(state):
            state['deadline'] = 0
            save(state)
            raise RollbackError('Deployment failed or expired. Recovery remains armed.')
        state['phase'] = 'ready'
        save(state)


def install(previous):
    """Install the root-owned rollback program and enable its boot timer.

    Args:
        previous: Current deployment, if any.
    """
    if previous and previous['phase'] not in TERMINAL:
        raise RollbackError('Resolve the current deployment before updating the rollback service.')
    source = Path(__file__).resolve().parent
    for original, destination, mode in (
        (Path(__file__), COMMAND, '0755'),
        (source / SERVICE, UNIT_DIR / SERVICE, '0644'),
        (source / TIMER, UNIT_DIR / TIMER, '0644'),
    ):
        subprocess.run(['install', '-D', '-o', 'root', '-g', 'root', '-m', mode, str(original), str(destination)],
                       capture_output=True, check=True)
    systemctl('daemon-reload').check_returncode()
    systemctl('enable', '--now', TIMER).check_returncode()
    systemctl('restart', TIMER).check_returncode()
    systemctl('is-active', '--quiet', TIMER).check_returncode()


def dispatch(args):
    """Apply a rollback operation and print its non-private result.

    Args:
        args: Parsed command and arguments.
    """
    if args.action == 'run-apply':
        run_apply(args)
        return

    with locked_state() as state:
        if args.action == 'install':
            install(state)
            return
        if args.action == 'arm':
            arm(args, state)
            return
        if args.action == 'check':
            if state and state['phase'] not in TERMINAL and expired(state):
                restore(state)
            if state and state['phase'] in TERMINAL:
                snapshot = STATE_DIR / SNAPSHOT
                if snapshot.exists():
                    shutil.rmtree(snapshot)
            return
        if args.action == 'status':
            if not args.id:
                systemctl('is-enabled', '--quiet', TIMER).check_returncode()
                systemctl('is-active', '--quiet', TIMER).check_returncode()
            print(state['phase'] if state and (not args.id or state['id'] == args.id) else 'idle')
            return
        if not state or state['id'] != args.id or expired(state):
            raise RollbackError('The deployment ID is no longer eligible for this operation.')
        if args.action == 'renew' and state['phase'] in LIVE:
            state.update(phase='verified', deadline=now() + state['window'])
            save(state)
            print('verified')
            return
        if args.action == 'confirm' and state['phase'] == 'verified':
            state['phase'] = 'confirmed'
            save(state)
            print('confirmed')
            return
        if args.action != 'apply' or state['phase'] != 'armed':
            raise RollbackError('The deployment is in the wrong phase for this operation.')

    command = [argument.replace('$', '$$') for argument in args.command]
    subprocess.run(['systemd-run', '--quiet', '--wait', '--collect', '--service-type=exec',
                    f'--unit={apply_unit(args.id)}', f'--working-directory={Path.cwd()}',
                    '--property=StandardOutput=null', '--property=StandardError=null',
                    '--property=KillMode=control-group', '--property=TimeoutStopSec=5s',
                    str(COMMAND), 'run-apply', args.id, *command],
                   capture_output=True, check=True)
    # systemd can report an explicitly stopped service as a successful exit.
    with locked_state() as state:
        if not state or state['id'] != args.id or (
            state['phase'] != 'confirmed' and (state['phase'] not in LIVE or expired(state))
        ):
            raise RollbackError('Deployment did not finish before recovery. Check the VPS status.')
        print(state['phase'])


def main():
    """Parse and run the server command with redacted failure output."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('install', 'check'):
        commands.add_parser(action)
    arm_command = commands.add_parser('arm')
    arm_command.add_argument('--file', type=Path, action='append', required=True)
    arm_command.add_argument('--service', action='append', default=[])
    arm_command.add_argument('--seconds', type=int, default=300)
    for action in ('apply', 'run-apply', 'renew', 'confirm', 'status'):
        command = commands.add_parser(action)
        command.add_argument('id', nargs='?' if action == 'status' else None)
        if action in ('apply', 'run-apply'):
            command.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if hasattr(args, 'id') and args.id and not re.fullmatch(r'[a-f0-9]{32}', args.id):
        parser.error('Invalid deployment ID.')
    if args.action in ('apply', 'run-apply') and (not args.command or not Path(args.command[0]).is_absolute()):
        parser.error('Pass an absolute command path after the deployment ID.')
    if args.action == 'arm' and not 60 <= args.seconds <= 3600:
        parser.error('The rollback window must be between 60 and 3600 seconds.')
    if os.geteuid() != 0:
        parser.exit(1, 'The VPS rollback command requires root.\n')
    os.umask(0o077)
    try:
        STATE_DIR.mkdir(mode=0o700, exist_ok=True)
        info = STATE_DIR.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
            raise RollbackError('Rollback state requires a root-owned directory with mode 0700.')
        dispatch(args)
    except RollbackError as error:
        parser.exit(1, f'{error}\n')
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, f'Rollback operation failed ({args.action}). Check the VPS state before proceeding.\n')


if __name__ == '__main__':
    main()
