# Guard a VPS deployment with a recovery point

The VPS keeps a recovery point while the personal computer checks an AI endpoint through the selected Clash Verge or Mihomo node. The workstation checks every 30 seconds. Each successful probe plus SSH renewal gives the deployment another five minutes by default. A failed check skips renewal, and the VPS restores the recovery point on expiry or after an unconfirmed VPS reboot. The timer checks about every ten seconds. The deployment stays provisional until explicitly confirmed.

## Set up the two endpoints

**On the VPS**, install the rollback command and boot timer once from a trusted checkout. This requires Python 3.8 or later, GNU coreutils, systemd 240 or later, and root access.

```bash
sudo python3 server/rollback/rollback.py install
sudo /usr/local/sbin/clash-proxy-rollback status
```

**On the personal computer**, use Python 3.8 or later and OpenSSH. Copy `client/user-config.example/rollback.json` to `client/user-config/rollback.json`. The private file is already ignored by Git. On macOS or Linux, set its permissions with `chmod 600 client/user-config/rollback.json`. On Windows, keep the file under your user account and restrict access to that account. Use `--config /path/to/rollback.json` before the client subcommand to read a file outside the checkout.

- Set `ssh_host` to an alias in your SSH config. Keep the SSH address, login and key selection in that config. Use an established host key and non-interactive authentication. `ssh_sudo` selects `sudo -n` for the remote command. Set it to `false` when the alias already logs in as root. Verify that SSH can reach the VPS independently of the proxy being tested.
- Set `proxy_port` to the running Mihomo HTTP or mixed loopback port. Set `controller_socket` to the running Unix socket and `controller_port` to `null`, or set `controller_port` to the running loopback API port and leave `controller_socket` empty. Supply the controller's local secret when it requires one. Keep the controller local.
- Set `node` to the exact name of the concrete VPS node in the running profile. Set `probe_url` to a public HTTPS endpoint for the AI service and `expected_status` to its known healthy response over your current proxy. Select an address without sign-in, URL credentials, query parameters, or cookies. The check verifies TLS, the actual Mihomo outbound node, and the expected HTTP response. Use the actual AI client to validate account access and authenticated requests.

## Make a guarded change

1. On the personal computer, verify the SSH management path, VPS timer, and current proxy route.

   ```bash
   python3 client/rollback.py preflight
   ```

2. On the VPS, register every file the change can replace or create and every running service that must restart after restoration. Prepare the change as a synchronous command that exits after its writes and service operations finish. The following recovery point covers an Xray configuration and unit change.

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback arm \
     --file /usr/local/etc/xray/config.json \
     --file /etc/systemd/system/xray.service \
     --service xray.service
   ```

   Save the printed deployment ID. Use `--seconds` at `arm` time to set a window between 60 and 3,600 seconds. The same window applies to each renewal. Files must be under existing root-owned directories. A symlink entry restores the link itself, so register its target too if the deployment will write through it.

3. On the VPS, run the prepared change through `apply`. Use the returned ID and your own prepared command. Pass credentials through private files used by that command, keeping them out of the command arguments.

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback apply DEPLOYMENT_ID /absolute/path/to/apply-change.sh
   ```

4. On the personal computer, run the monitor for the same ID. It can start as soon as the VPS is armed. It renews only after `apply` succeeds and the live probe matches the selected node.

   ```bash
   python3 client/rollback.py watch DEPLOYMENT_ID
   ```

5. After verifying the change in the actual client, confirm from another terminal on the same computer. This runs a fresh probe before confirming. The watcher exits after it observes the VPS result. Use the `status` subcommand with the same ID to recheck it. Use `py -3` instead of `python3` on Windows if that is how Python is launched on your computer.

   ```bash
   python3 client/rollback.py confirm DEPLOYMENT_ID
   python3 client/rollback.py status DEPLOYMENT_ID
   ```

On apply failure, expiry, or unconfirmed reboot, the VPS stops the managed deployment process, restores the registered files, and restarts the listed services. The recovery state is under `/var/lib/clash-proxy-rollback` with root-only access. Once recovery or confirmation succeeds, the timer removes the saved files. If restoration fails, the VPS retains the recovery point and the timer retries. Check server progress with `/usr/local/sbin/clash-proxy-rollback status DEPLOYMENT_ID` as root, or inspect the `clash-proxy-rollback.service` journal from the VPS console if SSH is unavailable.

This procedure covers individual files and the active runtime state of the listed services. Service enablement changes, package upgrades, data migrations, firewall or SELinux state, cloud networking, and changes outside the declared files need their own recovery procedure. The full VPS installer can change those resources, so the Xray example above only covers the illustrated Xray change. Closing the monitor, sleeping the computer, losing SSH, or losing the AI endpoint stops renewal and can cause a rollback even if the new VPS configuration is healthy.
