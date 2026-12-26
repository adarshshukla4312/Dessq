---
doc_id: IT-002
title: Hardware Refresh and Software Access Policy
category: IT
version: 2.6
effective_date: 2026-01-10
owner: IT Infrastructure
---

# Hardware Refresh and Software Access Policy

## §1.1 Standard Laptop Refresh Cycle
Company-issued laptops follow a **36-month (3-year) hardware refresh cycle**, aligned with manufacturer warranty expiration. Employees become eligible to request a replacement unit starting **60 calendar days before** their laptop's warranty expiry date. Early refresh is approved only when:
- Diagnostic tests confirm battery maximum capacity has fallen below **75%**, or
- Hardware suffers an unrepairable defect or verified CPU/RAM bottleneck approved by the Engineering Manager.

## §1.2 Approved Hardware Configurations
- **Engineering & Data Science:** MacBook Pro 14"/16" (M3 Pro/M4 Pro, 32GB+ RAM) or ThinkPad X1 Carbon / P14s (Ubuntu 24.04 LTS, 32GB RAM).
- **Product, Design & Research:** MacBook Pro 14"/16" (M3 Pro, 32GB RAM) with optional external 4K display (Dell UltraSharp U2723QE).
- **Operations, HR & Finance:** MacBook Air 13"/15" (M3, 16GB RAM) or Dell Latitude 7450 (Windows 11 Pro).

## §2.1 Software Access and SaaS Licensing
All software access requests must follow the **Principle of Least Privilege** and be routed through the IT Helpdesk with manager approval. Pre-approved developer tools (VS Code, Docker Desktop, GitHub Copilot, JetBrains suite, Figma Viewer, Postman) are granted within **4 business hours**. Elevated licenses (Figma Full Editor, AWS/GCP production roles, BigQuery admin, database write credentials) require Department Head plus Security Engineering sign-off and expire automatically after 90 days unless renewed.

## §3.1 Unapproved Software and Personal Devices
Installing pirated software, unlicensed fonts, unvetted browser extensions, or remote-access daemons (AnyDesk, TeamViewer personal) on corporate devices is prohibited. Personal phones may access Slack and corporate email only via managed MDM work profiles enforcing biometric lock and remote-wipe capability.
