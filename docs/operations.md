# Freesia operations

## Configuration

The main settings in `server/config/setup.conf` are listed below.

- `XRAY_PORT`
- `PUBLIC_IP`
- `PUBLIC_IPV6`
- `REALITY_SERVER_NAME`
- `REALITY_DEST`
- `SUBSCRIPTION_PORT`
- `SUBSCRIPTION_NAME`
- `CLASH_PROXY_NAME`
- `CLASH_DIRECT_EXTRA_DOMAINS`

`CLASH_DIRECT_EXTRA_DOMAINS` changes the server-managed defaults in the published subscription. Personal computer rules belong in `client/user-config/` instead.

The default nodes are `TCP IPv4` and, when available, `TCP IPv6`. Existing custom values of `CLASH_PROXY_NAME` keep the `-ipv6` suffix for the second node. After a rename, refresh the existing subscription, check the selected node and update any local references to the old name, including the rollback monitor.

The default subscription display name is `VLESS REALITY`. To customize it, set `SUBSCRIPTION_NAME='My VPS'`. The installer prints a full URL ending in `/<private-token>/My%20VPS.yaml` for that example. Clients can read the title from the HTTP response or the URL's filename. Existing URLs continue to work, and existing profiles may keep their local names. The setting does not rename nodes.

Notes:

- `server/config/setup.conf.example` is only a template.
- `server/config/setup.conf` is private, machine-specific, and ignored by Git.
- Generated runtime values are written back to `server/config/setup.conf` after a successful install.
- `PUBLIC_IPV6=AUTO_DETECT` publishes an additional IPv6 REALITY node and IPv6 subscription URLs when the VPS has a globally routable IPv6 address. Set it to an explicit address when automatic detection is unavailable.
- REALITY listeners explicitly accept the client version advertised by Mihomo (`1.8.2`). Generated nodes enable `reality-opts.support-x25519mlkem768`; use a Mihomo build that supports this option. These settings have been verified with Xray 26.11.9 and Mihomo 1.19.33.
- The REALITY TCP listener enables TCP keepalive after 90 seconds of inactivity, with a 30-second probe interval, to help release connections whose peers are no longer reachable.
- Keep UUIDs, REALITY keys, short IDs, tokens, private IPs, and subscription URLs out of commits and public messages.

Run the installer with root privileges:

```bash
sudo bash server/install-ubuntu.sh
```

or:

```bash
sudo bash server/install-centos.sh
```

When installation finishes, the script prints the private IPv4 subscription and provider URLs. If `PUBLIC_IPV6` is available, it also prints IPv6 equivalents whose sslip.io hostnames resolve through AAAA records.

- Full subscription URL for Clash-compatible clients and Shadowrocket. Its format is selected from the client's HTTP `User-Agent`.
- Node provider URL ending in `-provider.yaml` for a local Mihomo config.

To install the optional dashboard on a supported Debian-family VPS, follow the [dashboard installation and access instructions](../server/traffic/README.md). The dashboard installer checks the existing server first and prints the HTTPS address, administrator username, and command to retrieve the initial password. It does not require rerunning the proxy installer.

All URLs reuse `SUB_TOKEN`. Keep them private. Every subscription contains both IPv4 and IPv6 nodes when IPv6 publishing is enabled. The address family of the subscription URL selects how the client fetches the file.

The IPv4 and IPv6 nodes select how the client connects to the VPS. Both Xray and Freesia UDP (Hysteria 2) reuse the shared Google IPv4 domain list (`server/scripts/google-ipv4-domains.sh`: `googleapis.com`, `google.com`, `clients6.google.com`, `gstatic.com`, and `googleusercontent.com`) through an IPv4-only `google-ipv4` outbound. Freesia UDP evaluates all private, reserved, multicast, and link-local `reject(...)` rules ahead of the `google-ipv4` suffix rules, keeps `direct` (`mode: "auto"`) as the default outbound for non-Google traffic, and preserves explicit public IP literals.

The subscription service accepts a single `.yaml` filename below `/<private-token>/` for the full subscription. The older `/<private-token>.yaml` URL and the exact provider URL also work. The homepage, `/index.html`, token directories, unknown tokens, and other files return HTTP 404. Custom tokens may contain only letters, digits, dots, underscores, or hyphens.

Subscription URLs are printed in the installer's terminal output, not on a public webpage. Keep that output out of public CI/CD logs. Closing the homepage does not revoke credentials already downloaded; rotating `SUB_TOKEN` revokes old download links, while rotating `XRAY_UUID` also requires updating installed clients.

## Client Usage

On your personal computer:

1. Open Clash Verge, Mihomo, or another Clash-compatible client.
2. Create a new subscription profile.
3. Paste the subscription URL printed by the VPS installer.
4. Update the subscription.
5. Select and enable the imported profile.

The generated subscription profile includes:

- `proxies`
- `proxy-groups` (`PROXY` stays a manual selector with `Auto` first, and `Auto` is a `url-test` group with `interval: 180`, `timeout: 3000`, `tolerance: 100`, `expected-status: 204` so degraded nodes are bypassed automatically while preserving manual control)
- `rules`

On an iPhone or iPad using Shadowrocket, open **Home -> `+`**, choose **Type: Subscribe**, and paste the full `.yaml` subscription URL directly into Shadowrocket. Enter the display name in **Remarks**: Shadowrocket can show the host name when this field is blank, even if the server sends a subscription title. When Shadowrocket fetches that `.yaml` URL with its default `User-Agent`, the server returns a native Base64 node list sharing the server addresses, credentials, and VLESS transport settings with the Clash profiles, using Shadowrocket's **Chrome140** fingerprint for `X25519MLKEM768` (use a Shadowrocket version that lists Chrome140 under the node's TLS fingerprint settings). When Hysteria 2 is enabled, UDP nodes use a single primary port in the URI authority with the `mport` query parameter for port hopping.

To use the server-managed routing rules in Shadowrocket as a local configuration file, open **Config -> `+`**, paste the matching `.conf` URL (the same tokenized URL with `.conf` instead of `.yaml`), download it, and tap the downloaded entry to choose **Use Config**. The `.conf` file mirrors the repository's direct and proxy domain rules in native Shadowrocket `[General]` and `[Rule]` format.

Other clients receive Clash YAML, on both computers and phones. They must support Clash YAML subscriptions, VLESS + REALITY, and the `X25519MLKEM768` key share. A browser or a client with a custom `User-Agent` that does not identify it as Shadowrocket also receives YAML.

The VPS installer also writes generated examples to `client/local-config/`. That directory is ignored by Git and is never the source of personal routing rules.

Server-managed rules explicitly route Dianping, Meituan, Amap, and their supporting domains through `DIRECT`. Other domestic services use `GEOSITE,cn,DIRECT` and `GEOIP,CN,DIRECT,no-resolve` before the final proxy fallback. Explicit GitHub, OpenAI, and Gemini/Google proxy rules take precedence over these domestic fallbacks; personal prepended rules still take precedence over server defaults.

Homebrew's application, formula API, GitHub container registry, and container download host use `DIRECT`. The registry and download host are shared with other applications. Homebrew downloads from other hosts follow their usual rules.

Hong Kong and Macao education domains under `edu.hk` and `edu.mo` use `DIRECT`, along with listed institution domains that use other suffixes. The additional domains are based on the [Hong Kong Education Bureau's institution list](https://www.studyinhongkong.edu.hk/en/hong-kong-education/universities-and-higher-education.php) and [Macao's education institution directory](https://portal.dsedj.gov.mo/webdsejspace/site/studyinmacau/en/campus-information.html).

## Personal Routing Rules

Personal domain rules are stored separately from the VPS subscription. Subscription updates cannot overwrite them.

Initialize the private local files on Windows:

```bat
.\client\manage-user-rules.cmd init
```

Edit these Git-ignored files:

- `client/user-config/direct-domains.txt`: one domain suffix per line routed through `DIRECT`.
- `client/user-config/proxy-domains.txt`: one domain suffix per line routed through the stable `PROXY` group.
- `client/user-config/provider-url.txt`: the private node provider URL printed by this project's VPS installer for a standalone Mihomo config.

Blank lines and `#` comments are ignored. Domains are normalized to lowercase and rendered as `DOMAIN-SUFFIX`. More specific subdomains are ordered before their parent domains. The same domain cannot appear in both policy files.

Validate the local inputs:

```bat
.\client\manage-user-rules.cmd validate
```

Generated files belong under `client/local-config/`:

- `clash-verge-user-rules.yaml`: persistent subscription enhancement rules.
- `mihomo.yaml`: complete local Mihomo config when `provider-url.txt` is configured.

To apply the Clash Verge rules:

1. Run `.\client\manage-user-rules.cmd copy`.
2. Right-click the current VPS subscription in Clash Verge Rev.
3. Select **Edit Rules**, then **Advanced**.
4. Paste, save, and update the subscription.

The rules use `prepend`, so personal choices win when a server-managed rule conflicts. The text files under `client/user-config/` are the source of truth; update them before copying again.

For standalone Mihomo, paste the provider URL printed by the VPS installer into `provider-url.txt`, run `.\client\manage-user-rules.cmd render`, and load `client/local-config/mihomo.yaml`. Mihomo updates nodes every hour while personal and server-default rule snapshots remain local. `render` fails rather than leaving a stale Mihomo file when the Provider URL is missing or invalid.

The old generated `custom-routing-rules.yaml` is no longer produced. Existing copies are legacy files and are not deleted automatically.

## Validation

Validate a generated local profile with:

```bash
bash client/validate-subscription.sh client/local-config/clash-verge-check.yaml
```

The validation checks for the required Clash profile sections and parses the YAML structure when PyYAML is available.

Run the local rule and rendering tests from the personal computer:

```powershell
& .\client\tests\manage-user-rules.tests.ps1
```

```bash
bash server/tests/xray-config.tests.sh
bash server/tests/freesia-udp-config.tests.sh
```

```bash
bash client/tests/render-configs.tests.sh
```

Verify access to a running subscription service using private environment values:

```bash
SUBSCRIPTION_TEST_BASE_URL='https://<subscription-host>:<port>' \
SUBSCRIPTION_TEST_TOKEN='<private-token>' \
SUBSCRIPTION_TEST_NAME='VLESS REALITY' \
bash server/tests/subscription-access.tests.sh
```

This checks both subscription formats and their display name, confirms the provider always returns YAML, and verifies that public discovery paths and unknown files return HTTP 404. Omit `SUBSCRIPTION_TEST_NAME` to check that both title headers agree without testing a specific name. The script does not print private URLs or response bodies.

## Updating

For changes to Xray routing or the published Clash subscription rules on an existing VPS, use the matching scope in the [guarded deployment procedure](vps-rollback.md).

### Updating Freesia UDP (Hysteria 2) Google IPv4 routing

The `Auto` (`url-test`) proxy group includes `UDP IPv4` and `UDP IPv6`, so deploying this `/etc/freesia-udp.json` routing update on the VPS is required before using `Auto`, `UDP IPv4`, or `UDP IPv6` safely with Google AI clients such as `agy`. Updating `/etc/freesia-udp.json` does not modify `xray.service`, leaving `TCP IPv4` and `TCP IPv6` available as fallbacks throughout the rollout.

1. Run a read-only pre-check on the VPS from the repository checkout. This merges only `outbounds` and `acl` into a temporary `.json` file and validates it with the installed Hysteria `2.14.1` binary (`acl test`):

   ```bash
   sudo bash server/udp/update-routing-ubuntu.sh --check
   ```

2. Arm `clash-proxy-rollback` for `/etc/freesia-udp.json` and `freesia-udp.service`:

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback arm \
     --file /etc/freesia-udp.json \
     --service freesia-udp.service \
     --seconds 300
   ```

3. Apply the routing update with the returned `DEPLOYMENT_ID`:

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback apply DEPLOYMENT_ID \
     /bin/bash "$PWD/server/udp/update-routing-ubuntu.sh"
   ```

4. Verify on the personal computer:
   - Confirm `TCP IPv6` remains unaffected.
   - Switch Clash/Mihomo to `UDP IPv4`, then repeat with `UDP IPv6`:
     - Request `https://api64.ipify.org/` and verify it returns the VPS public egress IP (allowing IPv6 when available for non-Google traffic).
     - Request `https://daily-cloudcode-pa.googleapis.com/` and verify it exits over IPv4 and returns HTTP `401` rather than `400 User location is not supported`.
     - Verify `agy` end-to-end on both `UDP IPv4` and `UDP IPv6` before selecting `Auto`.

5. Confirm only after both UDP nodes pass. If using `client/rollback.py confirm DEPLOYMENT_ID`, point its `--config` `node` at a tested UDP node (for example `UDP IPv4`) so confirmation probes test `freesia-udp.service` directly; otherwise confirm on the VPS after completing the manual UDP checks:

   ```bash
   sudo /usr/local/sbin/clash-proxy-rollback renew DEPLOYMENT_ID
   sudo /usr/local/sbin/clash-proxy-rollback confirm DEPLOYMENT_ID
   ```

Rollback options:

- **Automatic:** Do not renew or confirm. After the 300-second window expires, `clash-proxy-rollback.timer` restores `/etc/freesia-udp.json` and restarts `freesia-udp.service`; `sudo /usr/local/sbin/clash-proxy-rollback status DEPLOYMENT_ID` reports `rolled-back`.
- **Manual:** Restore the saved `/etc/freesia-udp.json` with mode `0600` and owner `root:root`, then run `sudo systemctl restart freesia-udp.service && sudo systemctl is-active --quiet freesia-udp.service`.

Use the matching VPS installer for initial setup or changes that need coordinated configuration of the proxy, Caddy, and the firewall. For an existing VPS, prepare recovery for the affected resources before running the full installer.

```bash
sudo bash server/install-ubuntu.sh
```

or:

```bash
sudo bash server/install-centos.sh
```

Tracked files under `client/active-config/` are public examples. Generated machine-local files belong under `client/local-config/`. Personal inputs under `client/user-config/` are not regenerated or tracked by Git.

If `SUB_TOKEN` changes, replace the URL in `client/user-config/provider-url.txt` and rerun `render`. The domain files do not need to change. If a Clash Verge subscription is deleted and re-imported, run `copy` and paste the rules into the new profile once.

## Uninstall

Ubuntu or Debian-like systems:

```bash
sudo bash server/uninstall-ubuntu.sh
```

CentOS, RHEL, Rocky Linux, AlmaLinux, or Fedora-like systems:

```bash
sudo bash server/uninstall-centos.sh
```
