#!/usr/bin/env python3
"""Renew a VPS recovery deadline after checking the local proxy path."""

import argparse
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import time
from urllib.parse import urlsplit


DEFAULT_CONFIG = Path(__file__).resolve().parent / 'user-config' / 'rollback.json'
REMOTE_COMMAND = '/usr/local/sbin/clash-proxy-rollback'
LOOPBACK = '127.0.0.1'
INTERVAL = 30
TIMEOUT = 5
MAX_EGRESS_RESPONSE = 64
TERMINAL = {'confirmed', 'rolled-back', 'idle'}
LIVE = {'ready', 'verified'}
PHASES = TERMINAL | LIVE | {'armed', 'applying', 'restoring'}


class ProbeError(Exception):
    """Report a health check failure without printing machine-specific values."""


def read_config(path, *, require_probe=True):
    """Validate private data before using it for local probes and remote commands.

    Args:
        path: JSON configuration path.
        require_probe: Whether the command needs the workstation probe settings.

    Returns:
        Parsed private settings.
    """
    with path.open(encoding='utf-8-sig') as source:
        if os.name == 'posix' and stat.S_IMODE(os.fstat(source.fileno()).st_mode) & 0o077:
            raise ProbeError('Protect the private config with chmod 600.')
        config = json.load(source)
    if not isinstance(config, dict):
        raise ProbeError('The private config must be a JSON object.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', config.get('ssh_host', '')):
        raise ProbeError('Specify a host alias from the local SSH config.')
    if type(config.get('ssh_sudo', True)) is not bool:
        raise ProbeError('ssh_sudo must be a boolean.')
    if not require_probe:
        return config
    proxy_port = config.get('proxy_port')
    controller_port = config.get('controller_port')
    controller_socket = config.get('controller_socket', '')
    secret = config.get('controller_secret', '')
    for port in (proxy_port, controller_port) if controller_port is not None else (proxy_port,):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ProbeError('Specify valid loopback ports.')
    if bool(controller_socket) == (controller_port is not None):
        raise ProbeError('Specify exactly one controller socket or controller port.')
    if controller_socket and (not isinstance(controller_socket, str) or not Path(controller_socket).is_absolute()):
        raise ProbeError('Specify an absolute Mihomo controller socket path.')
    if not isinstance(secret, str) or not secret.isascii() or any(ord(char) < 32 or ord(char) > 126 for char in secret):
        raise ProbeError('Invalid Mihomo controller secret.')
    node = config.get('node')
    if not isinstance(node, str) or not node.strip() or node.upper() in {'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'COMPATIBLE'}:
        raise ProbeError('Specify the exact leaf node name for the VPS.')
    https_target(config.get('probe_url', ''))
    if not config.get('egress_probe_url'):
        raise ProbeError('Configure egress_probe_url in the private config before running a probe.')
    https_target(config['egress_probe_url'])
    addresses = config.get('expected_egress_ips')
    if not isinstance(addresses, list) or not addresses or any(not isinstance(value, str) for value in addresses):
        raise ProbeError('Configure expected_egress_ips with the VPS public addresses in the private config.')
    try:
        addresses = {ipaddress.ip_address(value) for value in addresses}
    except ValueError:
        raise ProbeError('Expected egress addresses must be IP literals.') from None
    if any(not address.is_global or address.is_multicast or getattr(address, 'scope_id', None)
           for address in addresses):
        raise ProbeError('Expected egress addresses must be public unicast IPs.')
    config['expected_egress_ips'] = addresses
    status = config.get('expected_status')
    if type(status) is not int or not 200 <= status <= 499:
        raise ProbeError('Specify the probe endpoint’s expected HTTP status.')
    return config


def https_target(url):
    """Validate a public probe address that carries no credentials.

    Args:
        url: Privately configured HTTPS URL.

    Returns:
        Parsed HTTPS URL.
    """
    if not isinstance(url, str) or not url.isascii() or any(ord(char) <= 32 or ord(char) > 126 for char in url):
        raise ProbeError('Specify a public HTTPS probe URL.')
    target = urlsplit(url)
    if (target.scheme != 'https' or not target.hostname or target.username is not None
            or target.port not in (None, 443) or '?' in url or '#' in url):
        raise ProbeError('The probe URL must use HTTPS port 443 and contain only a host and path.')
    return target


def connections(config):
    """Read active Mihomo connections through the private local controller.

    Args:
        config: Validated private settings.

    Returns:
        Connection records for immediate in-memory evaluation.
    """
    controller = http.client.HTTPConnection(LOOPBACK, config.get('controller_port'), timeout=TIMEOUT)
    try:
        if config.get('controller_socket'):
            controller.sock = socket.socket(socket.AF_UNIX)
            controller.sock.settimeout(TIMEOUT)
            controller.sock.connect(config['controller_socket'])
        headers = {}
        if config.get('controller_secret'):
            headers['Authorization'] = f"Bearer {config['controller_secret']}"
        controller.request('GET', '/connections', headers=headers)
        response = controller.getresponse()
        if response.status != 200:
            raise ProbeError('Mihomo controller rejected the connection check.')
        return json.load(response)['connections']
    finally:
        controller.close()


def probe_target(config, url, status, *, read_egress=False):
    """Check a fresh HTTPS connection against its exact Mihomo connection record.

    Args:
        config: Validated private settings.
        url: Public endpoint to probe.
        status: Expected HTTP response status.
        read_egress: Whether the response body carries the observed source IP.

    Returns:
        The selected node's provider and the response body, if requested.
    """
    target = urlsplit(url)
    connection = http.client.HTTPSConnection(LOOPBACK, config['proxy_port'], timeout=TIMEOUT)
    connection.set_tunnel(target.hostname, 443)
    try:
        connection.connect()
        source_port = str(connection.sock.getsockname()[1])
        for record in connections(config):
            metadata = record['metadata']
            if (str(metadata.get('sourcePort')) == source_port
                    and metadata.get('host', '').lower() == target.hostname
                    and record.get('chains', [])[:1] == [config['node']]):
                provider = (record.get('providerChains') or [])[:1]
                break
        else:
            raise ProbeError('Mihomo did not route the probe through the selected VPS node.')
        connection.request('GET', target.path or '/', headers={'Host': target.hostname, 'Connection': 'close'})
        response = connection.getresponse()
        if response.status != status:
            raise ProbeError('A probe endpoint returned an unexpected HTTP status.')
        body = response.read(MAX_EGRESS_RESPONSE + 1) if read_egress else b''
        return provider, body
    finally:
        connection.close()


def probe(config):
    """Check AI connectivity and the public egress of the selected provider node.

    Args:
        config: Validated private settings.
    """
    ai_provider, _ = probe_target(config, config['probe_url'], config['expected_status'])
    egress_provider, response = probe_target(config, config['egress_probe_url'], 200, read_egress=True)
    if ai_provider != egress_provider:
        raise ProbeError('The two probes used different Mihomo providers.')
    try:
        if len(response) > MAX_EGRESS_RESPONSE:
            raise ValueError
        address = ipaddress.ip_address(response.decode('ascii').strip())
    except ValueError:
        raise ProbeError('The egress endpoint did not return one plain IP address.') from None
    if address not in config['expected_egress_ips']:
        raise ProbeError('The observed egress does not match the configured VPS.')


def remote(config, action, identifier=None):
    """Call the existing SSH management channel without logging remote output.

    Args:
        config: Validated private settings.
        action: Server-side status, renew, or confirm operation.
        identifier: Optional deployment ID.

    Returns:
        The reported deployment phase.
    """
    command = ['sudo', '-n'] if config.get('ssh_sudo', True) else []
    command.extend([REMOTE_COMMAND, action])
    if identifier:
        command.append(identifier)
    try:
        result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                                 '-o', f'ConnectTimeout={TIMEOUT}', config['ssh_host'], *command],
                                capture_output=True, text=True, check=True, timeout=2 * TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        raise ProbeError('The VPS management command failed.') from None
    phase = result.stdout.strip()
    if phase not in PHASES:
        raise ProbeError('The VPS did not report a recognized deployment phase.')
    return phase


def watch(config, identifier):
    """Renew after each healthy sample and stop when the VPS settles.

    Args:
        config: Validated private settings.
        identifier: Deployment ID to monitor.

    Returns:
        Zero only when the VPS confirms the deployment.
    """
    while True:
        try:
            phase = remote(config, 'status', identifier)
            if phase in TERMINAL:
                print(f'VPS status: {phase}.', flush=True)
                return 0 if phase == 'confirmed' else 1
            if phase in LIVE:
                probe(config)
                if remote(config, 'renew', identifier) != 'verified':
                    raise ProbeError('The VPS did not acknowledge renewal.')
                print('Proxy probe passed. VPS deadline renewed.', flush=True)
        except ProbeError as error:
            print(f'{error} No renewal sent or acknowledged.', flush=True)
        except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
            print('The local health check failed. No renewal sent.', flush=True)
        time.sleep(INTERVAL)


def main():
    """Run the local baseline check, deployment monitor, or confirmation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('preflight')
    for action in ('watch', 'status', 'confirm'):
        command = commands.add_parser(action)
        command.add_argument('id', nargs='?' if action == 'status' else None)
    args = parser.parse_args()
    identifier = getattr(args, 'id', None)
    if identifier and not re.fullmatch(r'[a-f0-9]{32}', identifier):
        parser.error('Invalid deployment ID.')
    try:
        config = read_config(args.config, require_probe=args.action != 'status')
        if args.action == 'watch':
            return watch(config, identifier)
        if args.action == 'status':
            print(remote(config, 'status', identifier))
        if args.action == 'preflight':
            if remote(config, 'status') not in TERMINAL:
                raise ProbeError('The VPS already has a deployment awaiting confirmation or recovery.')
            probe(config)
            print('VPS rollback timer, SSH management, and the AI and egress probes passed.')
        if args.action == 'confirm':
            probe(config)
            if remote(config, 'renew', identifier) != 'verified' or remote(config, 'confirm', identifier) != 'confirmed':
                raise ProbeError('The VPS did not confirm the deployment.')
            print('Deployment confirmed.')
    except ProbeError as error:
        parser.exit(1, f'{error}\n')
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        parser.exit(1, 'Unable to complete the rollback operation. Check the private configuration and local proxy.\n')
    except KeyboardInterrupt:
        parser.exit(130, '\nMonitoring stopped. The VPS deadline still applies.\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
