#!/usr/bin/python3
"""Manage a single recoverable VPS deployment."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import pwd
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
XRAY_CONFIG = Path('/usr/local/etc/xray/config.json')
XRAY_BINARY = Path('/usr/local/bin/xray')
SUBSCRIPTION_DIR = Path('/var/lib/clash-sub')
SCOPES = ('xray-routing', 'subscription-rules')
SYSTEMCTL_TIMEOUT = 15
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
    return subprocess.run(['systemctl', *arguments], capture_output=True, text=True, timeout=SYSTEMCTL_TIMEOUT)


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
        yield read_state()


def read_state():
    """Read the last atomic state without waiting for a service job."""
    try:
        return json.loads((STATE_DIR / 'state.json').read_text())
    except FileNotFoundError:
        return None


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


def validate_parents(path):
    """Require real parent directories writable only by root.

    Args:
        path: Entry whose ancestors must be protected.
    """
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RollbackError('Restore targets require real, root-owned parent directories.')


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
    validate_parents(path)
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


def validate_subscription_dir():
    """Check the dedicated service-owned directory before handling private files."""
    validate_parents(SUBSCRIPTION_DIR)
    info = SUBSCRIPTION_DIR.lstat()
    try:
        account = pwd.getpwnam('clashsub')
    except KeyError:
        raise RollbackError('The installed subscription service account is missing.') from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != account.pw_uid or info.st_mode & 0o027:
        raise RollbackError('The subscription directory must use the installer ownership and permissions.')


def subscription_file():
    """Find the existing Clash subscription without passing its name to a command."""
    validate_subscription_dir()
    candidates = []
    for provider in SUBSCRIPTION_DIR.glob('*-provider.yaml'):
        token = provider.name[:-len('-provider.yaml')]
        if re.fullmatch(r'[A-Za-z0-9._-]+', token):
            full = SUBSCRIPTION_DIR / f'{token}.yaml'
            if provider.is_file() and not provider.is_symlink() and full.is_file():
                candidates.append(full)
    if len(candidates) != 1:
        raise RollbackError('Expected one installed Clash subscription and its provider file.')
    return candidates[0]


def private_file(path):
    """Open an existing private regular file without following a final symlink.

    Args:
        path: Private file to open.

    Returns:
        An opened binary file. The caller closes it.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    handle = os.fdopen(os.open(path, flags), 'rb')
    info = os.fstat(handle.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o7037:
        handle.close()
        raise RollbackError('An installed configuration must be a private regular file.')
    return handle


def write_private(source, destination, contents=None):
    """Write private data with the original metadata without using paths as subprocess arguments.

    Args:
        source: Original regular file whose metadata must be preserved.
        destination: New temporary file to write.
        contents: Optional bytes to publish instead of copying the original.
    """
    with private_file(source) as original, destination.open('xb') as output:
        if contents is None:
            shutil.copyfileobj(original, output)
        else:
            output.write(contents)
        output.flush()
        info = os.fstat(original.fileno())
        os.fchown(output.fileno(), info.st_uid, info.st_gid)
        descriptor_path = Path('/proc/self/fd') / str(original.fileno())
        shutil.copystat(descriptor_path if descriptor_path.exists() else source, destination)
        os.fchmod(output.fileno(), stat.S_IMODE(info.st_mode))
        os.fsync(output.fileno())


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
    scope = getattr(args, 'scope', None)
    subscriptions = []
    if scope == 'xray-routing':
        paths, services = [XRAY_CONFIG], ['xray.service']
    elif scope == 'subscription-rules':
        paths, services = [], []
        subscriptions = [subscription_file()]
    else:
        paths = list(dict.fromkeys(args.file))
        services = list(dict.fromkeys(args.service))
        if getattr(args, 'with_subscriptions', False):
            full = subscription_file()
            subscriptions = [full, full.with_name(full.stem + '-provider.yaml'),
                             full.with_name(full.stem + '-shadowrocket.txt')]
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
    for index, path in enumerate(paths + subscriptions):
        present = True
        if path in subscriptions:
            write_private(path, snapshot / str(index))
        elif validate_path(path):
            if scope == 'xray-routing':
                write_private(path, snapshot / str(index))
            else:
                copy_file(path, snapshot / str(index))
        elif scope:
            raise RollbackError('The supported deployment scope requires an existing configuration.')
        else:
            present = False
        files.append({'path': str(path), 'present': present})
    sync_directory(snapshot)
    save({'id': identifier, 'phase': 'armed', 'scope': scope, 'files': files, 'services': services,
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
    if state['phase'] != 'restoring':
        state['phase'] = 'restoring'
        save(state)
    if 'pending_files' not in state:
        unit = apply_unit(state['id'])
        load_state = systemctl('show', '--property=LoadState', '--value', unit)
        if load_state.stdout.strip() != 'not-found':
            systemctl('stop', unit).check_returncode()
        state['pending_files'] = list(range(len(state['files'])))
        save(state)
    for index in list(state['pending_files']):
        try:
            restore_file(state, index)
        except (OSError, RollbackError, subprocess.SubprocessError):
            continue
        state['pending_files'].remove(index)
        save(state)
    if state['pending_files']:
        raise RollbackError('Some files could not be restored. Recovery will retry.')

    current_boot = boot_id()
    if state.get('restart_boot') != current_boot:
        if state['services']:
            systemctl('daemon-reload').check_returncode()
        state.update(restart_boot=current_boot, pending_services=list(state['services']))
        save(state)
    for service in list(state['pending_services']):
        try:
            systemctl('restart', service).check_returncode()
            systemctl('is-active', '--quiet', service).check_returncode()
        except (OSError, subprocess.SubprocessError):
            continue
        state['pending_services'].remove(service)
        save(state)
    if state['pending_services']:
        raise RollbackError('Some services could not be restarted. Recovery will retry.')
    state['phase'] = 'rolled-back'
    save(state)
    print('Deployment rolled back.', flush=True)


def restore_file(state, index):
    """Restore one snapshot entry without exposing private paths.

    Args:
        state: Deployment with the original files.
        index: Snapshot index to restore.
    """
    record = state['files'][index]
    path = Path(record['path'])
    subscription = path.parent == SUBSCRIPTION_DIR
    if subscription:
        validate_subscription_dir()
    else:
        validate_path(path)
    if not record['present']:
        path.unlink(missing_ok=True)
    else:
        with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
            replacement = Path(temporary) / 'restore'
            original = STATE_DIR / SNAPSHOT / str(index)
            if subscription:
                write_private(original, replacement)
            else:
                copy_file(original, replacement)
            replacement.replace(path)
    sync_directory(path.parent)


def publish_scope(state, command):
    """Render and publish only the configuration section registered by the scope.

    Args:
        state: Armed deployment with the existing file to preserve.
        command: Repository renderer for the selected scope.
    """
    path = Path(state['files'][0]['path'])
    scope = state['scope']
    rendered = subprocess.run(command, capture_output=True, check=True, timeout=SYSTEMCTL_TIMEOUT).stdout
    if scope == 'subscription-rules':
        validate_subscription_dir()
    with private_file(path) as original:
        current = original.read()
    if scope == 'xray-routing':
        original_config = json.loads(current)
        new_config = json.loads(rendered)
        for section in ('outbounds', 'routing'):
            original_config[section] = new_config[section]
        contents = (json.dumps(original_config, indent=2) + '\n').encode()
    else:
        header, marker, rules = current.partition(b'\nrules:\n')
        if (not marker or b'\nproxies:\n' not in header or b'\nproxy-groups:\n' not in header
                or any(line and not line.startswith((b'  - ', b'#')) for line in rules.splitlines())):
            raise RollbackError('The installed subscription needs a final generated rules section.')
        bypass_lines = [line for line in rules.splitlines() if re.fullmatch(
            rb'  - IP-CIDR6?,[^,]+/(?:32|128),DIRECT,no-resolve', line
        )]
        if (not bypass_lines or not rendered.endswith(b'  - MATCH,PROXY\n')
                or any(not line.startswith(b'  - ') for line in rendered.splitlines())):
            raise RollbackError('The rendered rules are empty or invalid.')
        contents = header + marker + b'\n'.join(bypass_lines) + b'\n' + rendered

    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        candidate = Path(temporary) / ('candidate.json' if scope == 'xray-routing' else 'candidate.yaml')
        write_private(path, candidate, contents)
        if scope == 'xray-routing':
            subprocess.run([str(XRAY_BINARY), 'run', '-test', '-config', str(candidate)],
                           capture_output=True, check=True, timeout=SYSTEMCTL_TIMEOUT)
        candidate.replace(path)
    sync_directory(path.parent)
    if scope == 'xray-routing':
        systemctl('restart', 'xray.service').check_returncode()
        systemctl('is-active', '--quiet', 'xray.service').check_returncode()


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
        if state.get('scope'):
            publish_scope(state, args.command)
            result = 0
        else:
            result = subprocess.run(args.command, check=False).returncode
    except (OSError, ValueError, TypeError, KeyError, RollbackError, subprocess.SubprocessError):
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
    if args.action == 'status':
        if not args.id:
            systemctl('is-enabled', '--quiet', TIMER).check_returncode()
            systemctl('is-active', '--quiet', TIMER).check_returncode()
        state = read_state()
        print(state['phase'] if state and (not args.id or state['id'] == args.id) else 'idle')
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
        scope = state.get('scope')
        if scope:
            if args.command:
                raise RollbackError('A predefined scope already selects the deployment command.')
            renderer = Path.cwd() / 'server/rollback/render.sh'
            if not renderer.is_file():
                raise RollbackError('Run this deployment from the repository root.')
            args.command = ['/bin/bash', str(renderer), scope]
        elif not args.command:
            raise RollbackError('A custom deployment needs an absolute command path.')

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
    targets = arm_command.add_mutually_exclusive_group(required=True)
    targets.add_argument('--file', type=Path, action='append')
    targets.add_argument('--scope', choices=SCOPES)
    arm_command.add_argument('--with-subscriptions', action='store_true',
                             help='Also snapshot the full, provider and Shadowrocket files with --file.')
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
    if ((args.action == 'run-apply' and not args.command)
            or (getattr(args, 'command', None) and not Path(args.command[0]).is_absolute())):
        parser.error('Pass an absolute command path after the deployment ID.')
    if args.action == 'arm' and args.scope and (args.service or args.with_subscriptions):
        parser.error('A predefined scope already selects its files and services.')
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
