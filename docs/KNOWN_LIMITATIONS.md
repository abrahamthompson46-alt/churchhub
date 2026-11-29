# ChurchHub — Known Limitations (RC1)

**Version:** `2.0.0-rc1`  
**Date:** 22 July 2026  
**Companion:** `RELEASE_NOTES_RC1.md`, `SECURITY_VALIDATION_REPORT.md`, `RISK_REGISTER.md`

This document lists **accepted** limitations at RC1. Items marked **Blocker** must be resolved before general availability; **Pilot OK** may proceed with documented mitigations.

---

## 1. Security & identity

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-SEC-01 | MFA_ENCRYPTION_KEY required in production (not PythonAnywhere); SECRET_KEY fallback decrypt remains | Low | Yes | Set the key and run `reencrypt_mfa_secrets` |
| KL-SEC-02 | MFA verify is cache-throttled (not account `is_active` lock) | Low | Yes | Keep Redis so throttle is shared across workers |
| KL-SEC-03 | Report Center sync/async exports now require `export_reports_csv|excel|pdf` (2026-11-28); spot-check other export paths | Low | Yes | Deny export overrides for roles that may view-only |
| KL-SEC-04 | Session listing UI not implemented (epoch + absolute timeout exist) | Low | Yes | Profile logout-all; 12h absolute age |
| KL-SEC-05 | Password expiration not implemented (history exists for privileged roles) | Low | Yes | Rotate finance passwords operationally |

---

## 2. Data & privacy

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-DAT-01 | No product-wide soft-delete; flyer and report-export file purge exist | Medium | Yes | Clerk process for deceased/transferred members; do not delete journals |
| KL-DAT-02 | Formal RoPA / DPIA not in repository | Low | Yes | Ops privacy pack external |
| KL-DAT-03 | Member erasure is manual / partial | Medium | Yes | Document church-level process |

---

## 3. Finance

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-FIN-01 | Some void/reversal paths may auto-approve reversal journals | Medium | Yes | Dual-control policy; review audit log |
| KL-FIN-02 | MFA privileged set may not include all finance approver roles | Medium | Yes | Enroll approvers as TREASURY or override MFA policy in staging only |
| KL-FIN-03 | Ledger app is UI over `transactions` SoR — not a second ledger | Info | Yes | Train treasurers on single SoR |

---

## 4. Operations & infrastructure

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-OPS-01 | **Current:** Django serves ACL on every `/media/` request (`church_system.urls` → `protected_media`). Production uses `MEDIA_X_ACCEL_REDIRECT` + Nginx `location /internal-media/`. Repo template `deploy/nginx/churchhub.conf` proxies catch-all `/media/` to Gunicorn (not disk `alias`). **Production VPS** `mychurch.zreta.com` verified 2026-11-29: `vps_hardening_check.sh` fail=0 (proxy + internal-media; anonymous probe 302). Re-run hardening after any Nginx edit; never leave a backup `*.bak` vhost in `sites-enabled`. | Low | Yes | `bash deploy/scripts/vps_hardening_check.sh`; keep branding `alias` only for explicit public paths |
| KL-OPS-02 | LocMemCache if Redis missing with multi-worker Gunicorn | Critical | **No** | `REDIS_URL` required in production settings |
| KL-OPS-03 | Restore drill is operator-owned but **scripted** on VPS (`deploy/scripts/vps_setup_restore_drill.sh`); `check_production_ready` flags logs older than 90 days. Evidence on pilot VPS: `drill_20261129_145529.json`. | Medium | Yes (with drill log) | Quarterly `restore_drill`; fresh `backup_database --verify` |
| KL-OPS-04 | Celery/Beat optional in dev; required for backups/async at scale | Medium | Yes | Run worker + Beat in pilot prod |
| KL-OPS-05 | No built-in blue/green or canary deploy | Low | Yes | Render/manual rollback |

---

## 5. Testing & quality

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-QA-01 | No in-repo load/performance test harness | Medium | Yes | Phase 4 static review; monitor pilot |
| KL-QA-02 | Python 3.14 local dev may hit Django test-client template copy bug | Low | Yes | CI uses Python 3.13; use `SiteControlClientHarness` in isolation tests |
| KL-QA-03 | RC1 focused suite: 1/80 health test flaky on long runs | Low | Yes | Re-run after migrate; CI full suite |
| KL-QA-04 | Local venv may run Django 5.x while `requirements.txt` pins `Django>=6.0.6` | Medium | Yes | Deploy from CI lock / fresh venv on 3.13+ |

---

## 6. Documentation

| ID | Limitation | Severity | Pilot OK? | Mitigation |
|----|------------|----------|-----------|------------|
| KL-DOC-01 | Phase 0 archives / July 2026 audit may still say “MFA stub” or empty AI_CONTEXT | Low | Yes | Use `docs/AI_CONTEXT/SYSTEM_OVERVIEW.md` + `SECURITY/AUTHENTICATION.md` |
| KL-DOC-02 | `OPERATIONS_RUNBOOK.md` predates authenticated `/metrics/` | Low | Yes | Use `PRODUCTION_RUNBOOK.md` |
| KL-DOC-03 | `PRODUCTION_READINESS_REPORT.md` some Beat/audit items stale vs code | Low | Yes | This file + Security report |

---

## 7. Product scope (not bugs)

| Item | Notes |
|------|-------|
| No public REST API | Server-rendered Django only |
| No mobile native apps | Responsive web |
| No built-in payment gateway | Manual / external giving reconciliation |
| No multi-language UI | English primary |
| Events module | Spec exists; meetings cover core path |

---

## 8. RC1 migration note

RC1 adds **consistency-only** migrations (index renames, audit `action` field alignment). They do not change business rules. **All environments must run `migrate` before serving traffic** or `/health/ready/` will return 503 (pending migrations check).

---

## Severity legend

| Level | Meaning |
|-------|---------|
| Critical | Must fix or mitigate before any production traffic |
| High | Must fix for pilot unless explicit waiver + compensating control |
| Medium | Track; waiver acceptable for pilot |
| Low | Post-GA backlog |
| Info | By design |
