# Guard a VPS deployment with a recovery point

The VPS keeps a recovery point while the personal computer checks an AI endpoint and the VPS's public egress through the selected Clash Verge or Mihomo node. The workstation waits 30 seconds between checks. Each successful pair of probes plus SSH renewal gives the deployment another five minutes by default. A failed check skips renewal, and the VPS restores the recovery point on expiry or after an unconfirmed VPS reboot. The timer checks about every ten seconds. The deployment stays provisional until explicitly confirmed.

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
- Set `expected_egress_ips` to the public IPv4 or IPv6 addresses independently verified for the VPS managed by `ssh_host`. Set `egress_probe_url` to an HTTPS endpoint that returns the caller's IP as plain text, such as the endpoint in the example. Add both fields to any existing private rollback config before running `preflight`. Route this endpoint and the AI endpoint through the same Mihomo node and provider. The check requires an egress IP unique to the intended VPS. For a VPS behind shared NAT, use a distinct egress address before relying on this check to identify it. The IP service sees the proxy's normal public connection. The expected address list and SSH settings stay in the private file.

## Make a guarded change

1. On the personal computer, verify the SSH management path, VPS timer, and current proxy route.

   ```bash
   python3 client/rollback.py preflight
   ```

2. On the VPS, run these commands from the repository root. Select `xray-routing` to update the installed Xray configuration's `outbounds` and `routing` sections. The command validates the merged configuration against the installed Xray binary before replacing the file and restarting Xray. Select `subscription-rules` to update the rules of the existing full Clash subscription. This scope keeps the installed node settings, VPS address bypass rules, provider file, and active subscription token. It finds the private filename on the VPS and does not include it in command arguments.

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback arm --scope xray-routing
   ```

   Save the printed deployment ID. Use `--seconds` at `arm` time to set a window between 60 and 3,600 seconds. The same window applies to each renewal.

3. On the VPS, apply the selected scope using the returned ID.

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback apply DEPLOYMENT_ID
   ```

4. On the personal computer, run the monitor for the same ID. It can start as soon as the VPS is armed. It renews only after `apply` succeeds and the live probe matches the selected node.

   ```bash
   python3 client/rollback.py watch DEPLOYMENT_ID
   ```

5. Verify the change in the actual client. For a rules update, refresh the full Clash subscription and verify the changed rule before confirming. Run confirmation from another terminal on the same computer. This runs fresh probes before confirming. The watcher exits after it observes the VPS result. Use the `status` subcommand with the same ID to recheck it. Use `py -3` instead of `python3` on Windows if that is how Python is launched on your computer.

   ```bash
   python3 client/rollback.py confirm DEPLOYMENT_ID
   python3 client/rollback.py status DEPLOYMENT_ID
   ```

On apply failure, expiry, or unconfirmed reboot, the VPS stops the managed deployment, restores registered files, and restarts listed services. Each systemd call has a timeout. If one service cannot restart, recovery attempts the remaining services and retries the pending work on the next tick. The recovery state lives under `/var/lib/clash-proxy-rollback` with root-only access. The timer removes saved files after recovery or confirmation succeeds. Query the deployment by ID to see progress even while restarts are pending. If SSH is unavailable, use the VPS console and inspect the `clash-proxy-rollback.service` journal.

For other file-only changes, use `arm --file /absolute/path --service example.service` and `apply DEPLOYMENT_ID /absolute/path/to/apply-change.sh`. Repeat the flags for every affected file and running service. Use a synchronous command and existing root-owned parent directories. A symlink entry restores the link itself. Register its target too if the deployment will write through it. Keep tokens and token-bearing paths out of commands. The built-in subscription scope handles the existing private filename automatically.

For a node rename, use `arm --file "$PWD/server/config/setup.conf" --with-subscriptions` from the VPS checkout. This adds the three existing subscription files to the snapshot without putting private filenames in command arguments. Apply a synchronous file-only update. Verify the full profile, provider and native mobile response before confirmation. Keep the monitor on the current node until the local subscription refresh, then set its private `node` to the selected new name.

The full installer, listener and credential changes, service enablement, package upgrades, data migrations, firewall or SELinux state, and cloud networking require recovery for their additional effects. Closing the monitor, sleeping the computer, or losing SSH, AI, or egress connectivity can also let an otherwise healthy deployment expire.
