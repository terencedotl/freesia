# RPRX, the current VLESS service and a UDP backup

Reviewed 2026-12-17 against local commit `48e148c`, the deployed checkout at `cfb50bb` and the running services. The production checks were read-only. All protocol changes and failure tests ran on isolated local processes.

**Keep the existing TCP primary on both IPv4 and IPv6. Trial Hysteria 2 as a separate UDP backup before considering changes to VLESS encryption or transport.** The current service already matches the proposed primary. A backup on the same VPS can cover a protocol-specific failure, but a host outage can still take down all four endpoints.

## What is running

| Component | Observed on the review date | Decision |
| --- | --- | --- |
| Xray-core | The VPS process reported [26.11.9](https://github.com/XTLS/Xray-core/releases/tag/v26.11.9), the latest stable release on the review date. Its configuration has one VLESS inbound using TCP, REALITY and `xtls-rprx-vision`. | Keep the binary. The [installer](../../server/scripts/install-common.sh#L141-L150) skips an installed Xray, so check the running version on future upgrades. |
| REALITY | The server target is `www.cloudflare.com:443`. The accepted name and the two clients' SNI are `www.cloudflare.com`, matching the [example settings](../../server/config/setup.conf.example#L10-L11). | The [REALITY target and client server address](https://github.com/XTLS/REALITY/blob/main/README.en.md) have different roles. The client dials the VPS. The target participates in the handshake and fallback. Authenticated proxy traffic exits through the VPS. |
| Clash Verge Rev | Installed 2.5.10. Its running API reported Mihomo 1.19.33. [Clash Verge Rev 2.6.0](https://github.com/clash-verge-rev/clash-verge-rev/releases/tag/v2.6.0) bundles [Mihomo 1.19.35](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.35). | The newer core passed the checks below. Test the app update separately from any protocol change. The 1.19.35 [REALITY handshake](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/component/tls/reality.go#L58-L76) still advertises 1.8.2, matching the configured minimum. |
| Server subscriptions | Both addresses lead to the same VLESS service. [XUDP](https://github.com/XTLS/Xray-core/discussions/252) carries application UDP traffic inside this TCP path. No Hysteria listener was found on the VPS. | Keep both addresses. IPv4 and IPv6 identify how the client reaches the server. Neither determines the IP family used for every destination. |
| Selection | The controller reported both `PROXY` and `Auto` as manual selectors, matching the [generator](../../server/scripts/install-common.sh#L494-L508). The [routing rules](../../server/scripts/clash-rules.sh#L541-L552) use `PROXY`. | Publishing extra nodes alone leaves selection manual. Preserve the existing manual control and offer an explicit [ordered fallback](https://wiki.metacubex.one/en/config/proxy-groups/fallback/) choice inside it if automatic recovery is wanted. |

## What RPRX and VLESS Encryption mean

[RPRX](https://github.com/RPRX) is the Project X contributor who authored [VLESS Encryption](https://github.com/XTLS/Xray-core/pull/5067), published the [XHTTP design](https://github.com/XTLS/Xray-core/discussions/4113) and released [Xray 26.11.9](https://github.com/XTLS/Xray-core/releases/tag/v26.11.9). The [current flow](../../server/scripts/install-common.sh#L292-L334) already uses XTLS Vision. Xray [maps TCP and RAW to the same transport](https://github.com/XTLS/Xray-core/blob/v26.11.9/infra/conf/transport_internet.go#L18-L25). The proposed two-transport design is a recommendation for this deployment. No first-party source reviewed prescribes this exact combination.

VLESS Encryption adds authenticated encryption and a key exchange inside VLESS. The existing `decryption: "none"` disables only that layer. REALITY still protects the connection. [Xray performs the extra handshake before reading the VLESS request](https://github.com/XTLS/Xray-core/blob/v26.11.9/proxy/vless/inbound/inbound.go#L269-L292), so changing it affects every client on that listener. It cannot provide a second route if TCP fails.

The [generated nodes](../../client/render-client-configs.sh#L35-L52) already support hybrid X25519MLKEM768 key exchange in REALITY. The [negotiated group](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/component/tls/reality.go#L174-L175) was not measured. [ML-DSA-65 verification](https://github.com/XTLS/Xray-core/blob/v26.11.9/infra/conf/transport_security.go#L209-L213) is a separate option absent from [Mihomo 1.19.35's REALITY fields](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/adapter/outbound/reality.go#L12-L17).

## Test evidence

The macOS ARM64 tests used the installed Mihomo 1.19.33 binary and the official Go 1.22 build of 1.19.35. The downloaded Xray, Mihomo and Hysteria artifacts matched the SHA-256 digests published in their respective GitHub releases.

### Existing service over the public network

Each isolated core used one existing node at a time. The exit check compared the address returned by [ipify](https://api64.ipify.org/) with the VPS addresses without recording them. A separate HTTPS request checked [Google's connectivity endpoint](https://www.gstatic.com/generate_204).

| Client to VPS | Mihomo 1.19.33 | Mihomo 1.19.35 |
| --- | --- | --- |
| TCP over IPv4 | VPS exit matched, HTTP 204 | VPS exit matched, HTTP 204 |
| TCP over IPv6 | VPS exit matched, HTTP 204 | VPS exit matched, HTTP 204 |

The live full profile passed the [repository validator](../../client/validate-subscription.sh) including YAML parsing and both cores' configuration tests. The two nodes matched the provider and local profile. The [native mobile response](../../server/scripts/install-common.sh#L531-L565) returned two matching VLESS entries when requested with a Shadowrocket user agent. No iPhone import or device connection was tested.

### Isolated protocol comparison

Both Mihomo versions produced the same results against Xray 26.11.9. The lab used temporary credentials, a local TLS 1.3 target, the [repository's SOCKS collector](../../server/traffic/collector.py) as the test outbound and local echo services. Each pass included two 1 KiB TCP exchanges, a verified TLS 1.3 connection carrying 64 KiB and a 1 KiB UDP echo. The optional encryption cases used the ML-KEM-768 authentication pair produced by Xray. These checks establish compatibility only.

| Outer transport with REALITY | Vision | VLESS Encryption | Result on both clients |
| --- | --- | --- | --- |
| TCP | On | Off | Pass |
| TCP | On | On at both ends | Pass |
| TCP | On | Server only | No TCP echo within three seconds |
| XHTTP | On | Off | Client rejected the Vision connection |
| XHTTP | Off | Off | Pass |
| XHTTP | On | On at both ends | Pass |

The failed XHTTP combination agrees with [RPRX's explanation](https://github.com/XTLS/Xray-core/issues/5576#issuecomment-3777656762) and [Xray's connection checks](https://github.com/XTLS/Xray-core/blob/v26.11.9/proxy/vless/inbound/inbound.go#L561-L576). [Vision Seed](https://github.com/XTLS/Xray-core/pull/5102) remains a draft. Defer XDRIVE as well. [RPRX describes the Google Drive backend as a public test](https://github.com/XTLS/Xray-core/pull/7352), and a [breaking change](https://github.com/XTLS/Xray-core/pull/7548) landed after the stable release.

### Hysteria 2 and failover on loopback

The [Hysteria 2.14.1 server](https://github.com/HyNetworks/hysteria/releases/tag/app/v2.14.1) used a temporary certificate pinned by the test clients. Each client connected over [QUIC over UDP](https://v2.hysteria.network/docs/developers/Protocol/). Local UDP relays mapped ten candidate destination ports to one listener. The [Mihomo port hopping](https://wiki.metacubex.one/en/config/proxies/hysteria2/) interval was five seconds for this short test. Each run kept one TCP stream and a UDP association open for 13 rounds at one-second intervals, with 512 bytes per echo.

| Mihomo | QUIC address family | Distinct destination ports observed | TCP echoes | UDP echoes |
| --- | --- | ---: | ---: | ---: |
| 1.19.33 | IPv4 | 2 | 13/13 | 13/13 |
| 1.19.33 | IPv6 | 3 | 13/13 | 13/13 |
| 1.19.35 | IPv4 | 3 | 13/13 | 13/13 |
| 1.19.35 | IPv6 | 2 | 13/13 | 13/13 |

A separate IPv4 test paired the TCP primary with a fixed-port Hysteria backup. A local HTTP 204 check ran every two seconds. Both cores selected VLESS initially, selected Hysteria after the local Xray process stopped and returned to VLESS after restart. A fresh 1 KiB TCP echo passed at each stage. This tests new connections. Applications may have to reconnect existing sessions. The test did not combine hopping with automatic failover or reproduce Linux firewall handling.

## Upgrade order and acceptance

1. **Keep dual-stack VLESS as the default.** The current service needs no server upgrade for the proposed primary. Keep VLESS Encryption off unless an independent requirement justifies the extra key exchange and client migration.
2. **Evaluate an independent Hysteria service on the same VPS first.** [Xray also supports Hysteria](https://github.com/XTLS/Xray-examples/blob/main/Hysteria2/server.jsonc), but a separate process can survive an Xray restart and preserves the [monitoring helper's single-inbound assumption](../../server/traffic/prepare_original.py#L95-L124). It adds certificate renewal, service maintenance and separate traffic accounting. A second VPS would be needed for independent host availability.
3. **Measure fixed-port UDP before enabling hopping.** Compare both address families on the actual networks using the same destinations. Record handshake success, median and tail time to first byte, sustained throughput, reconnects and UDP loss. Repeat with hopping only if there is a port-specific problem. [Hysteria's documentation](https://v2.hysteria.network/docs/advanced/Port-Hopping/) notes that hopping cannot fix a path that blocks all UDP. Verify host and cloud firewall coverage, certificate validation and recovery before any rollout. The [Ubuntu installer](../../server/scripts/open-firewall-ubuntu.sh#L21-L29) currently opens the Xray service over TCP.
4. **Keep node selection reversible.** Test manual selection before offering automatic fallback. Check all four combinations of transport and address family, including IPv4-only access, unavailable UDP and a failed primary. Validate mobile import independently. The [Shadowrocket release history](https://apps.apple.com/us/app/shadowrocket/id932747118) mentions VLESS Encryption, which does not establish support for every subscription format or hopping option.

## Browser privacy is a separate test

[WebRTC ICE candidates](https://developer.mozilla.org/en-US/docs/Web/API/RTCIceCandidate/type) can include a local interface address (`host`), a mapped address learned via STUN (`srflx`) or a TURN address (`relay`). [RFC 8828](https://www.rfc-editor.org/rfc/rfc8828.html#section-3) explains how STUN may reveal a public address when a browser can use a direct path alongside a proxy. Compare each public candidate with the ISP address and the expected VPS egress of the same family. A local name or a private address alone does not demonstrate a public IP leak.

On the Mac, the public IPv4 address reported from Safari matched the client address observed by the VPS on a direct SSH session. It differed from both published node addresses and was absent from the Mac's local interface addresses. This identifies the network exit. It cannot establish how the page obtained it.

The active Mihomo API reported TUN, automatic routing and IPv6 enabled. Local UDP socket lookups selected the TUN source address for both sampled families without sending any datagrams. [Mihomo rules](https://wiki.metacubex.one/en/config/rules/) still include direct paths. No browser ICE candidates or matching live STUN decisions were captured. The HTTP exit tests cannot establish WebRTC privacy.

Compare the page's ordinary HTTP address with its WebRTC address. If both show the direct exit, check the page's routing first. If only a STUN candidate shows the direct exit, check the UDP route and actual rule decision, including IPv6. [WebKit's ICE filtering](https://webkit.org/blog/7763/a-closer-look-into-webrtc/) limits host candidates but can still allow server-reflexive addresses. Retest with a real call after any restrictions. Forcing a TCP fallback can reduce media quality. Changing the transport from the client to the VPS cannot protect packets that never enter that path.

## Deployment checks

- The VPS checkout could not read either the existing or canonical HTTPS remote without credentials after the repository became private. Use read-only repository access or transfer a reviewed revision from the workstation.
- The [rollback procedure](../vps-rollback.md) has predefined scopes for routing and subscription rules. The VPS did not have the rollback executable installed. A new listener, certificates, services and firewall rules would require additional recovery coverage.
- The deployed configuration sets `routeOnly` to false while the [renderer](../../server/scripts/install-common.sh#L312-L317) sets it to true. Keep routing constant during comparisons so a routing change cannot skew results.
