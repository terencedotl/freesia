---
name: vps-rollback
description: Protect authorized live changes to this project's VPS with a recovery point, a workstation proxy probe, and explicit confirmation. Use when about to execute a change on the actual VPS. Planning, repository edits, pushes without deployment, read-only checks, and workstation-only changes do not start this workflow.
---

# VPS rollback

Read [the guarded deployment procedure](../../../docs/vps-rollback.md) before changing the VPS. Run the workstation commands from the computer whose Clash Verge or Mihomo connection must remain usable.

For a fresh VPS without a working proxy to preserve, use the repository's first-install procedure. Set up recovery once the workstation has a working baseline.

1. Verify the authorized VPS and the effective files and services the change will touch. Install the recovery timer if it is missing and installation is within the authorized VPS task. Use the private workstation settings and require a successful `preflight` before arming. Keep configuration values, credentials, and connection records out of tool output and messages.
2. For the existing installation, select `xray-routing` for Xray outbound and routing changes or `subscription-rules` for publishing the full Clash subscription's rules. For another file-only change, register every affected file and service and prepare a synchronous command. Arrange separate recovery for additional side effects before running `apply`. Keep token-bearing filenames out of command arguments.
3. Run workstation `watch` with the deployment ID. After publishing rules, refresh the full Clash subscription and verify the changed rules. Run the requested acceptance checks on the real AI client if available. Confirm only after those checks pass or the user explicitly accepts the deployed result. Healthy AI and egress probes renew the deadline while you wait for acceptance.
4. On failure, let the VPS timer recover the deployment. Verify `rolled-back` and recheck the affected services and the workstation proxy path. On success, verify `confirmed` before ending the monitor. Report the observed deployment state and any acceptance checks that remain.
