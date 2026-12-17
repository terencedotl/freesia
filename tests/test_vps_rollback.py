"""Exercise rollback transitions and the workstation's renewal decision."""

import argparse
from contextlib import redirect_stdout
import importlib.util
import io
import ipaddress
import json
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
        self.timeout_service = None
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
        if arguments[0] == 'restart' and arguments[1] == self.timeout_service:
            with patch.object(server, 'locked_state', side_effect=AssertionError('Status acquired the lock')):
                state = server.read_state()
                self.assertEqual(self.run_command('status', id=state['id']), 'restoring')
            raise subprocess.TimeoutExpired(arguments, server.SYSTEMCTL_TIMEOUT)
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
        with self.assertRaises(server.RollbackError):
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

    def test_service_timeout_leaves_only_failed_service_pending(self):
        """Keep status available and continue independent restarts after a timeout."""
        other = 'other.service'
        identifier = self.run_command('arm', file=[self.config], service=[self.service, other], seconds=60)
        self.timeout_service = self.service
        self.clock = 160
        with self.assertRaises(server.RollbackError):
            self.run_command('check')
        self.assertEqual(server.read_state()['pending_services'], [self.service])
        self.timeout_service = None
        self.run_command('check')
        self.assertEqual(self.run_command('status', id=identifier), 'rolled-back')
        self.assertEqual(self.systemd_calls.count(('restart', other)), 1)

    def test_xray_scope_updates_routing_without_touching_other_sections(self):
        """Merge only routing and outbounds before restart and restore the original at expiry."""
        installed = {'inbounds': [{'port': 443}], 'routing': {'rules': ['before']}, 'log': {'loglevel': 'warning'}}
        rendered = {'inbounds': [{'port': 8443}], 'routing': {'rules': ['after']}, 'outbounds': []}
        self.config.write_text(json.dumps(installed))
        with patch.object(server, 'XRAY_CONFIG', self.config), patch.object(server, 'XRAY_BINARY', Path('/usr/bin/true')):
            identifier = self.run_command('arm', scope='xray-routing', seconds=60)
            self.run_command('run-apply', id=identifier, command=['/usr/bin/printf', '%s', json.dumps(rendered)])
            self.assertEqual(json.loads(self.config.read_text()), dict(installed, routing=rendered['routing'], outbounds=[]))
            self.clock = 160
            self.run_command('check')
            self.assertEqual(json.loads(self.config.read_text()), installed)

    def test_rename_recovery_restores_config_and_all_three_subscriptions(self):
        """Restore every renamed file without exposing tokenized names to subprocesses."""
        directory = self.state_dir.parent / 'subscription'
        directory.mkdir(mode=0o750)
        files = [directory / ('fixture-token' + suffix)
                 for suffix in ('.yaml', '-provider.yaml', '-shadowrocket.txt')]
        for index, path in enumerate(files):
            path.write_text(str(index))
            path.chmod(0o640)
        with patch.object(server, 'SUBSCRIPTION_DIR', directory), patch.object(server, 'validate_parents'), \
                patch.object(server.pwd, 'getpwnam', return_value=argparse.Namespace(pw_uid=os.getuid())), \
                patch.object(server.subprocess, 'run', wraps=subprocess.run) as calls:
            self.run_command('arm', file=[self.config], with_subscriptions=True, service=[], seconds=60)
            for path in [self.config, *files]:
                path.write_text('renamed')
            self.clock += 61
            self.run_command('check')
            self.assertEqual(self.config.read_text(), 'previous')
            for index, path in enumerate(files):
                self.assertEqual(path.read_text(), str(index))
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertNotIn('fixture-token', repr(calls.call_args_list))

    def test_subscription_scope_preserves_nodes_bypass_and_provider_on_apply_and_restore(self):
        """Publish just generated rules while keeping all token-bearing paths out of subprocesses."""
        directory = self.state_dir.parent / 'subscription'
        directory.mkdir(mode=0o750)
        full = directory / 'fixture-token.yaml'
        provider = directory / 'fixture-token-provider.yaml'
        header = b'mode: rule\nproxies:\n  - name: Test\nproxy-groups:\n  - name: PROXY\nrules:\n'
        bypass = b'  - IP-CIDR,192.0.2.1/32,DIRECT,no-resolve\n'
        original = header + bypass + b'  - MATCH,DIRECT\n'
        rules = b'  - DOMAIN,example.invalid,DIRECT\n  - MATCH,PROXY\n'
        full.write_bytes(original)
        full.chmod(0o640)
        provider.write_bytes(b'unchanged')

        with patch.object(server, 'SUBSCRIPTION_DIR', directory), patch.object(server, 'validate_parents'), \
                patch.object(server.pwd, 'getpwnam', return_value=argparse.Namespace(pw_uid=os.getuid())), \
                patch.object(server.subprocess, 'run', wraps=subprocess.run) as calls:
            identifier = self.run_command('arm', scope='subscription-rules', seconds=60)
            self.run_command('run-apply', id=identifier, command=['/usr/bin/printf', '%s', rules.decode()])
            self.assertEqual(full.read_bytes(), header + bypass + rules)
            self.clock = 160
            full.unlink()
            self.run_command('check')
            self.assertEqual(full.read_bytes(), original)
            self.assertEqual(full.stat().st_mode & 0o777, 0o640)
            self.assertEqual(provider.read_bytes(), b'unchanged')
            self.assertNotIn('fixture-token', repr(calls.call_args_list))


class WorkstationTests(unittest.TestCase):
    """Check how a connection record affects a deployment renewal."""

    def test_existing_config_supports_status_but_needs_egress_for_renewal(self):
        """Keep the operational status command usable before a private config is upgraded."""
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / 'rollback.json'
            fixture.write_text(json.dumps({'ssh_host': 'fixture', 'node': 'fixture-node', 'proxy_port': 7897,
                                          'controller_port': 9090, 'probe_url': 'https://ai.example.invalid/health',
                                          'expected_status': 200}))
            fixture.chmod(0o600)
            self.assertEqual(client.read_config(fixture, require_probe=False)['ssh_host'], 'fixture')
            with self.assertRaisesRegex(client.ProbeError, 'egress_probe_url'):
                client.read_config(fixture)

    def test_renewal_follows_only_the_matched_node(self):
        """Reject direct and fallback routes and require the probe's own connection."""
        config = {'node': 'fixture-node', 'proxy_port': 7897, 'probe_url': 'https://ai.example.invalid/health',
                  'expected_status': 200, 'egress_probe_url': 'https://ip.example.invalid/',
                  'expected_egress_ips': {ipaddress.ip_address('192.0.2.1')}}
        identifier = '0' * 32
        for chain, source_port, provider, observed, allowed in (
            (['DIRECT'], '52123', 'intended', b'192.0.2.1', False),
            (['other-node', 'fixture-node'], '52123', 'intended', b'192.0.2.1', False),
            (['fixture-node'], '52124', 'intended', b'192.0.2.1', False),
            (['fixture-node'], '52123', 'other', b'192.0.2.1', False),
            (['fixture-node'], '52123', 'intended', b'198.51.100.2', False),
            (['fixture-node', 'PROXY'], '52123', 'intended', b'192.0.2.1', True),
        ):
            with self.subTest(chain=chain, source_port=source_port, provider=provider, observed=observed):
                records = [
                    {'metadata': {'sourcePort': source_port, 'host': 'ai.example.invalid'},
                     'chains': chain, 'providerChains': ['intended']},
                    {'metadata': {'sourcePort': source_port, 'host': 'ip.example.invalid'},
                     'chains': chain, 'providerChains': [provider]},
                ]
                phases = ['ready', 'verified', 'confirmed'] if allowed else ['ready', 'rolled-back']
                with patch.object(client, 'remote', side_effect=phases) as remote, \
                        patch.object(client, 'connections', return_value=records), \
                        patch.object(client.time, 'sleep'), \
                        patch.object(client.http.client, 'HTTPSConnection') as https, redirect_stdout(io.StringIO()):
                    https.return_value.sock.getsockname.return_value = ('127.0.0.1', 52123)
                    https.return_value.getresponse.return_value.status = 200
                    https.return_value.getresponse.return_value.read.return_value = observed
                    self.assertEqual(client.watch(config, identifier), 0 if allowed else 1)
                    self.assertEqual(any(call.args[1] == 'renew' for call in remote.call_args_list), allowed)
