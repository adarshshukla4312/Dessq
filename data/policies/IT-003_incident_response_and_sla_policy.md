---
doc_id: IT-003
title: Incident Response, Helpdesk SLAs, and Escalation Policy
category: IT
version: 3.0
effective_date: 2026-02-15
owner: IT Infrastructure
---

# Incident Response, Helpdesk SLAs, and Escalation Policy

## §1.1 Ticket Priority Definitions
Helpdesk tickets are categorized by operational impact:
- **URGENT (P0):** Active security breach, leaked production credentials, phishing compromise, stolen unencrypted device, or company-wide SSO/VPN outage.
- **HIGH (P1):** Single employee completely locked out of work (lost YubiKey, dead laptop, broken SSO login), or MDM quarantine blocking active release duty.
- **MEDIUM (P2):** Degraded functionality with a workaround (intermittent VPN drops, external monitor flicker, SaaS access request, battery check).
- **LOW (P3):** General policy clarifications, minor configuration tweaks, ergonomic accessory requests, or future-dated hardware refresh scheduling.

## §1.2 First-Response and Resolution SLAs
| Priority | First Response SLA | Target Resolution SLA | Support Hours |
|---|---|---|---|
| **URGENT (P0)** | 15 minutes | 4 hours | 24x7 On-Call |
| **HIGH (P1)** | 1 business hour | 8 business hours | Mon–Sat 08:00–22:00 IST |
| **MEDIUM (P2)** | 4 business hours | 2 business days | Mon–Fri 09:00–19:00 IST |
| **LOW (P3)** | 1 business day | 5 business days | Mon–Fri 09:00–19:00 IST |

## §2.1 Lost or Stolen Device Protocol
Employees must report any lost or stolen laptop, phone, or hardware security key within **2 hours of discovery**. Security Engineering immediately executes remote session revocation, disables MDM device certificates, and issues a remote-wipe directive. Employees must obtain a local police acknowledgment/FIR copy within 48 hours for insurance claims.

## §3.1 Phishing and Suspicious Messages
Never click unexpected links, scan unknown QR codes, or approve unsolicited MFA push notifications ("MFA fatigue"). Report suspected phishing emails using the **Report Phish** button in Gmail/Outlook or create an `URGENT` IT security ticket. Reporting a simulated phishing drill promptly carries zero penalty.
