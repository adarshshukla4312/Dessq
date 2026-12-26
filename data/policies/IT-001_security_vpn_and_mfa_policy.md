---
doc_id: IT-001
title: Information Security, VPN, and MFA Policy
category: IT
version: 4.0
effective_date: 2026-03-01
owner: Security Engineering
---

# Information Security, VPN, and MFA Policy

## §1.1 Mandatory Multi-Factor Authentication (MFA)
All Dessq workforce accounts—including SSO, Google Workspace, GitHub, Jira, Slack, cloud consoles, and HR portals—require **phishing-resistant MFA**. SMS OTP and voice-call OTP are **prohibited** as primary factors. Employees must enroll at least one **FIDO2 hardware security key (YubiKey 5C NFC)** plus one backup authenticator app (Okta Verify FastPass or 1Password TOTP) within 24 hours of account activation.

## §1.2 MFA Reset Procedure
If an employee loses their YubiKey or replaces their phone, they must raise a **HIGH-priority IT ticket** via the helpdesk agent or call the Security Operations desk. IT Support verifies identity using a live video check with government-issued photo ID or manager attestation before issuing a temporary 24-hour bypass token. Replacement YubiKeys ship within 2 business days domestically.

## §2.1 Corporate VPN (WireGuard) Standards
Dessq uses **WireGuard-based Zero Trust VPN (`dessq-vpn`)** to reach staging/production clusters, internal Postgres databases, and private admin consoles. Split tunneling is enabled only for approved video-conferencing domains. Employees must connect via `dessq-vpn` whenever working on public Wi-Fi, airport networks, hotels, or co-working spaces.

## §2.2 Troubleshooting Intermittent VPN Drops
If WireGuard drops intermittently or fails handshakes:
1. Confirm your device passes MDM compliance checks (OS patch level and disk encryption active).
2. Switch transport from UDP port 51820 to the fallback TCP 443 relay profile (`dessq-vpn-fallback`) when behind restrictive corporate or hotel firewalls.
3. Verify local MTU is set to `1280` on macOS/Linux clients experiencing packet fragmentation.
4. If drops persist across two networks, submit a **MEDIUM-priority IT ticket** including your OS version, asset tag, and approximate disconnect timestamps.

## §3.1 Password, Secrets, and Credential Handling
Passwords for local vaults and non-SSO accounts must be at least **16 characters**, unique per service, and stored exclusively inside **1Password Enterprise**. Hardcoding API tokens, SSH private keys, or database passwords in source code, Slack messages, tickets, or AI prompts is strictly prohibited. Suspected secret exposure must be rotated within **1 hour** and reported as an `URGENT` security incident (see IT-003 §1.1).

## §4.1 Endpoint Encryption and MDM Baseline
All company laptops must enforce full-disk encryption (FileVault on macOS, BitLocker on Windows, LUKS on Ubuntu), automatic screen lock after **5 minutes** of inactivity, and minimum OS baselines: **macOS 15.0+**, **Windows 11 23H2+**, or **Ubuntu 24.04 LTS**. Devices out of compliance for more than 72 hours are quarantined from production VPN access until patched.
