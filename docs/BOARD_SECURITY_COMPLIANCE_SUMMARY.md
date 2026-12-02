# Board security and compliance summary (Current)

**Audience:** International board / pilot unions  
**Detail:** `docs/SECURITY/AUTHENTICATION.md`, `AUTHORIZATION.md`, `AUDIT_COMPLIANCE.md`

| Area | Current posture |
|------|-----------------|
| **Authentication** | Django sessions; optional MFA (platform policy); lockout and password history for privileged roles |
| **Authorization** | RBAC via permission matrix + org scope (church → denomination); server-side checks on every mutating view |
| **Tenancy** | Denomination wall + church/hierarchy scope; no client-only filtering for sensitive data |
| **Finance integrity** | Double-entry `transactions`; posted journals immutable; void/reversal patterns; maker–checker on approvals |
| **Remittance controls** | Two-lane model (settlement reclass vs bank payment); district inbound confirm; policy-effective dating |
| **Audit** | Domain audit logs (financial, member, platform, …); enterprise `AuditEvent` dual-write from finance |
| **Operations** | Scripted restore drill; backup verify; `/health/ready/` includes migration check |

**Planned (not claimed as live):** unified soft-delete, full REST `/api/v1/`, enforced MFA for all users.

**Demo personas:** `docs/DEVELOPMENT/BOARD_DEMO_PERSONAS.md` — separation of duties walkthrough.