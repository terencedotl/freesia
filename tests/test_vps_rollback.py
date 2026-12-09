"""Exercise rollback transitions and the workstation's renewal decision."""

import argparse
from contextlib import redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load_script(name, relative):
    """Load a command module without starting its CLI.

    Args:
        name: Unique module name for this test.
        relative: Script path relative to the repository.

    Returns:
        The loaded script module.
    """
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


server = load_script('server_rollback', 'server/rollback/rollback.py')
client = load_script('client_rollback', 'client/rollback.py')


class RecoveryTests(unittest.TestCase):
    """Use real file snapshots and a fake service manager."""

    def setUp(self):
        """Create test configuration files on a temporary filesystem tree."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.state_dir = base / 'state'
        self.state_dir.mkdir()
        self.config = base / 'config.json'
        self.config.write_text('previous')
        self.config.chmod(0o640)
        self.new_file = base / 'new.conf'
        self.service = 'fixture.service'
        self.clock = 100
        self.boot = 'first-boot'
        self.systemd_calls = []
        self.fail_restart = False
        for name, value in {
            'STATE_DIR': self.state_dir,
            'now': lambda: self.clock,
            'boot_id': lambda: self.boot,
            'systemctl': self.systemctl,
            'validate_path': os.path.lexists,
        }.items():
            patched = patch.object(server, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def systemctl(self, *arguments):
        """Record service operations and allow a controlled restart failure.

        Args:
            *arguments: Simulated systemctl invocation.

        Returns:
            Simulated subprocess result.
        """
        self.systemd_calls.append(arguments)
        stdout = str(os.getpid()) if '--property=MainPID' in arguments else ''
        code = int(arguments[0] == 'restart' and self.fail_restart)
        return subprocess.CompletedProcess(arguments, code, stdout)

    def run_command(self, action, **arguments):
        """Run the server dispatcher and return its public output.

        Args:
            action: Server operation to run.
            **arguments: Operation arguments.

        Returns:
            The command's standard output.
        """
        output = io.StringIO()
        with redirect_stdout(output):
            server.dispatch(argparse.Namespace(action=action, **arguments))
        return output.getvalue().strip()

    def apply(self, script):
        """Arm and simulate the systemd-managed deployment command.

        Args:
            script: Shell command for changing the fixture.

        Returns:
            The armed deployment ID.
        """
        identifier = self.run_command('arm', file=[self.config, self.new_file], service=[self.service], seconds=60)
        with self.assertRaises(server.RollbackError):
            self.run_command('renew', id=identifier)
        self.run_command('run-apply', id=identifier, command=['/bin/sh', '-c', script, 'sh',
                                                            str(self.config), str(self.new_file)])
        return identifier

    def test_expiry_restores_files_and_restarts_service(self):
        """Verify renewed expiry, new-file removal, permissions, and retry ordering."""
        identifier = self.apply('echo changed > "$1"; chmod 600 "$1"; touch "$2"')
        self.clock = 130
        self.assertEqual(self.run_command('renew', id=identifier), 'verified')
        self.clock = 161
        self.run_command('check')
        self.assertEqual(self.config.read_text().strip(), 'changed')
        self.clock = 190
        self.fail_restart = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command('check')
        self.assertEqual(self.run_command('status', id=identifier), 'restoring')
        self.fail_restart = False
        self.run_command('check')
        self.assertEqual(self.run_command('status', id=identifier), 'rolled-back')
        self.assertEqual(self.config.read_text(), 'previous')
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertFalse(self.new_file.exists())
        self.assertLess(self.systemd_calls.index(('stop', server.apply_unit(identifier))),
                        self.systemd_calls.index(('restart', self.service)))
        self.assertFalse((self.state_dir / server.SNAPSHOT).exists())

    def test_confirmation_keeps_files_after_restart(self):
        """Require post-apply verification and preserve a confirmed change."""
        identifier = self.apply('echo changed > "$1"')
        with self.assertRaises(server.RollbackError):
            self.run_command('confirm', id=identifier)
        self.run_command('renew', id=identifier)
        self.assertEqual(self.run_command('confirm', id=identifier), 'confirmed')
        self.boot = 'next-boot'
        self.run_command('check')
        self.assertEqual(self.config.read_text().strip(), 'changed')
        self.assertFalse((self.state_dir / server.SNAPSHOT).exists())

    def test_reboot_invalidates_unconfirmed_deadline(self):
        """Restore provisional files when the VPS returns on a new boot."""
        identifier = self.apply('echo changed > "$1"')
        self.boot = 'next-boot'
        self.clock = 10
        with self.assertRaises(server.RollbackError):
            self.run_command('renew', id=identifier)
        self.run_command('check')
        self.assertEqual(self.run_command('status', id=identifier), 'rolled-back')
        self.assertEqual(self.config.read_text(), 'previous')

    def test_clean_service_exit_cannot_report_an_incomplete_apply(self):
        """Verify a service manager's successful stop cannot pass as applied."""
        identifier = self.run_command('arm', file=[self.config], service=[], seconds=60)
        with patch.object(server.subprocess, 'run'), self.assertRaises(server.RollbackError):
            self.run_command('apply', id=identifier, command=['/bin/true'])


class WorkstationTests(unittest.TestCase):
    """Check how a connection record affects a deployment renewal."""

    def test_renewal_follows_only_the_matched_node(self):
        """Reject direct and fallback routes and require the probe's own connection."""
        config = {'node': 'fixture-node', 'proxy_port': 7897, 'probe_url': 'https://ai.example.invalid/health',
                  'expected_status': 200}
        identifier = '0' * 32
        for chain, source_port, allowed in (
            (['DIRECT'], '52123', False), (['other-node', 'fixture-node'], '52123', False),
            (['fixture-node'], '52124', False), (['fixture-node', 'PROXY'], '52123', True),
        ):
            with self.subTest(chain=chain, source_port=source_port):
                record = {'metadata': {'sourcePort': source_port, 'host': 'ai.example.invalid'}, 'chains': chain}
                phases = ['ready', 'verified', 'confirmed'] if allowed else ['ready', 'rolled-back']
                with patch.object(client, 'remote', side_effect=phases) as remote, \
                        patch.object(client, 'connections', return_value=[record]), \
                        patch.object(client.time, 'sleep'), \
                        patch.object(client.http.client, 'HTTPSConnection') as https, redirect_stdout(io.StringIO()):
                    https.return_value.sock.getsockname.return_value = ('127.0.0.1', 52123)
                    https.return_value.getresponse.return_value.status = 200
                    self.assertEqual(client.watch(config, identifier), 0 if allowed else 1)
                    self.assertEqual(any(call.args[1] == 'renew' for call in remote.call_args_list), allowed)
