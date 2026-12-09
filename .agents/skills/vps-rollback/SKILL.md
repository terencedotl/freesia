---
name: vps-rollback
description: Protect authorized live changes to this project's VPS with a recovery point, a workstation proxy probe, and explicit confirmation. Use when about to execute a change on the actual VPS. Planning, repository edits, pushes without deployment, read-only checks, and workstation-only changes do not start this workflow.
---

# VPS rollback

Read [the guarded deployment procedure](../../../docs/vps-rollback.md) before changing the VPS. Run the workstation commands from the computer whose Clash Verge or Mihomo connection must remain usable.

For a fresh VPS without a working proxy to preserve, use the repository's first-install procedure. Set up recovery once the workstation has a working baseline.

1. Verify the authorized VPS and the effective files and services the change will touch. Install the recovery timer if it is missing and installation is within the authorized VPS task. Use the private workstation settings and require a successful `preflight` before arming. Keep configuration values, credentials, and connection records out of tool output and messages.
2. Prepare a synchronous deployment command. Arm the recovery point for every affected file and service and capture the returned deployment ID. Run the change through the VPS `apply` command. When the deployment has side effects outside the supported scope, arrange recovery for those effects before running it.
3. Run the workstation `watch` command for that ID. Use the requested acceptance checks on the real AI client if available. Confirm only after those checks pass or the user explicitly accepts the deployed result. A healthy probe alone renews the deadline. If the user still needs to check the result, keep monitoring while waiting for their decision.
4. On failure, let the VPS timer recover the deployment. Verify `rolled-back` and recheck the affected services and the workstation proxy path. On success, verify `confirmed` before ending the monitor. Report the observed deployment state and any acceptance checks that remain.
