# ChurchHub — Enterprise Findings Register (12 October 2026)

**Scope:** Whole-product assessment of branch `feature/dashboard-member-summary` @ `f6c9721` plus noted working-tree diffs.  
**Does not replace:** `docs/SECURITY_FINDINGS_REGISTER.md` (14 Aug 2026 security program). Historical CH-SEC-* IDs remain there.  
**IDs in this file:** `CH-ENT-*`.  
**Severity:** Critical / High / Medium / Low / Informational.  
**Confidence:** Confirmed / Strongly Indicated / Unverified.  
**Class:** Security | Accounting-control | Workflow | Usability | Technical debt | Ops | Documentation | Opportunity.

No Critical exploit was **confirmed** from source inspection alone. Highest items are operational High and accounting-control High.

---

## Inventory

| ID | Sev | Confidence | Class | Title |
|----|-----|------------|-------|-------|
| CH-ENT-001 | High | Strongly Indicated | Ops / Security | Live media/TLS edge unverified; stale KL-OPS-01 can undo the Django media gate |
| CH-ENT-002 | High | Accepted | Accounting-control | Module journals skip ApprovalCase by design; checker uses actor_may_decide |
| CH-ENT-003 | Medium | Confirmed | Accounting-control | Enterprise audit dual-write is best-effort; hash chain is Python-only |
| CH-ENT-004 | Medium | Confirmed | Workflow / Usability | Pending reject has no reason; bulk approve lacks preflight |
| CH-ENT-005 | Medium | Confirmed | Documentation | SYSTEM_OVERVIEW / CURSOR_AUDIT still describe MFA stub and missing selectors |
| CH-ENT-006 | Medium | Remediated | Accounting-control | Settlement post requires open working day (2026-11-29) |
| CH-ENT-007 | Medium | Remediated | Accounting-control | Recon match audit + distinct finalizer (2026-11-29) |
| CH-ENT-008 | Medium | Remediated | Workflow | Remittance desk GET aligns with nav (view_dashboard_finance) |
| CH-ENT-009 | Medium | Confirmed | Ops | CI/deploy gaps (branch filter, 50% coverage, non-blocking audit, placeholder deploy) |
| CH-ENT-010 | Medium | Remediated | Usability | Remittance two-lane legend on desk, settlement, payment (2026-11-29) |
| CH-ENT-011 | Low | Strongly Indicated | Security (footgun) | Generic remittance `*_by_pk` selectors are unscoped |
| CH-ENT-012 | Low | Strongly Indicated | Security (tests) | CSRF middleware on; authenticated CSRF-negative tests narrow |
| CH-ENT-013 | Medium | Strongly Indicated | Accounting-control | Audit immutability bypassable with privileged DB / bulk ORM |
| CH-ENT-014 | Medium | Confirmed | Ops | Render blueprint omits MFA_ENCRYPTION_KEY and durable media |
| CH-ENT-015 | Low | Confirmed | Usability | Inconsistent empty states and page-shell |
| CH-ENT-016 | Medium | Strongly Indicated | Performance | Welfare/budget reports can N+1 across churches |
| CH-ENT-017 | Low | Confirmed | Usability | 403 page does not explain capability or church context |
| CH-ENT-018 | Low | Confirmed | Accessibility | Skip-link present; remaining unlabeled filters and icon-only portal nav |
| CH-ENT-019 | Informational | Confirmed | Opportunity | UNION/GC settlement GL still refused (product, not a bug) |
| CH-ENT-020 | Informational | Confirmed | Opportunity | No payment gateway; subscriptions are manual references |
| CH-ENT-021 | Low | Confirmed | Documentation | Invariants §16 vs findings register FIXED rows |
| CH-ENT-022 | Medium | Remediated | Ops | Restore drill + fresh backups demonstrated on VPS (2026-11-29) |

---

## CH-ENT-001 — High — Live edge and stale media-ops guidance

1. **Domain / module:** Deployment, Nginx, `church_system.media_views`  
2. **What exists:** Django always routes `media/<path:path>` to `protected_media` (`church_system/urls.py` lines 82–85). Production settings force HTTPS cookies/HSTS (`church_system/settings/production.py` 29–54). Repo Nginx template sends private media through Django (`deploy/nginx/churchhub.conf`). Historical CH-SEC-001 is FIXED in `docs/SECURITY_FINDINGS_REGISTER.md`. CH-SEC-P2 remains OPEN (hostname template vs live host).  
3. **What is wrong:** Live vhost, `X-Accel-Redirect` `internal`, and bucket policy cannot be proven from git. `docs/KNOWN_LIMITATIONS.md` KL-OPS-01 still says media is **not** served by Django when `DEBUG=False`, which contradicts `urls.py`. An operator following KL-OPS-01 could point Nginx at disk and **bypass** object ACL.  
4. **Impact:** Cross-tenant PII/export files if the edge skips Django.  
5. **Confidence:** Strongly Indicated (code vs docs Confirmed; live host Unverified).  
6. **Verify without destruction:** Compare live Nginx to `deploy/nginx/churchhub.conf`; request a foreign-church `/media/` path as a low-privilege user on **staging**; confirm 404 and no `X-Accel` on deny (pattern in `church_system/tests_media_access.py`).  
7. **Remediation:** Fix KL-OPS-01; run production-readiness checklist; keep Django as the only ACL gate.  
8. **Tests:** Existing media ACL tests; add a deploy-doc review checkbox. Migration: no.  
9. **Class:** Ops / Security  

---

## CH-ENT-002 — High — Module journals bypass ApprovalCase — **Accepted Current (2026-11-29)**

1. **By design:** Programmatic posters (settlement, payroll, welfare, asset capitalization) do **not** open multi-step `ApprovalCase` rows; HTTP queue remains the path for manual journals.  
2. **Current controls:** `approve_module_journal` → `resolve_authorized_journal_checker` → `actor_may_decide` (org scope, `approve_transactions`, delegation limits). Ineligible candidates (e.g. District Pastor) are skipped; fail closed → PENDING.  
3. **Tests:** `transactions/tests_auto_approve.py`; `remittance.tests.RemittancePolicyTests.test_church_settlement_requires_distinct_authorized_checker`.  
4. **Future (policy):** Route module journals through ApprovalCase only after product sign-off.  
5. **Class:** Accounting-control  

---

## CH-ENT-003 — Medium — Dual-write audit gap

1. **Module:** `transactions/repositories.py` 29–45; `audit/services.py`.  
2. **What exists:** `FinancialAuditLog` is created first; `emit_from_financial_audit` is try/except; failure is logged; financial row remains. `AuditEvent` is hash-chained per church with row locking.  
3. **Impact:** Controls dashboard / enterprise search can miss a material posting that still exists on the books and in `FinancialAuditLog`.  
4. **Verify:** Force `emit_from_financial_audit` to raise in a test; assert journal + FinancialAuditLog persist and a warning is logged.  
5. **Remediation:** Outbox table, or fail the financial transaction if enterprise audit is in-policy required (product decision: Current is fail-open on enterprise audit). Do not silently delete financial history.  
6. **Class:** Accounting-control  

---

## CH-ENT-004 — Medium — Pending reject/bulk UX

**Status (2026-11-26):** Addressed on `main` — HTTP reject requires POST `reason`; pending list shows church, maker, longer description, bulk JS confirm, expandable reject forms; CSRF-negative tests on approve/reject (`transactions/tests_pending_workflow.py`).

1. **Module:** `templates/transactions/pending.html`; `transactions/views.py` reject/bulk paths.  
2. **Class:** Workflow / Usability  

---

## CH-ENT-005 — Medium — Stale architecture docs

1. **Evidence:** `docs/AI_CONTEXT/SYSTEM_OVERVIEW.md` lines 56–58, 184 (selectors absent; MFA stub) vs `accounts/mfa.py`, widespread `selectors.py`.  
2. **Impact:** Agents and operators disable or skip real MFA/media/selector work.  
3. **Remediation:** Rewrite overview Current sections from code; mark CURSOR_AUDIT historical.  
4. **Class:** Documentation  

---

## CH-ENT-006 — Medium — Settlement vs working day — **Remediated (2026-11-29)**

1. **Evidence (was):** Church and district hierarchy settlement posts did not call `assert_working_day_allows_posting`.  
2. **Current:** `post_settlement_batch` (church) and `_post_hierarchy_settlement` (per child church) assert open working day on `batch.period_end`. Tests: `test_church_settlement_requires_open_working_day`.  
3. **Class:** Accounting-control  

---

## CH-ENT-007 — Medium — Reconciliation SoD — **Remediated (2026-11-29)**

1. **Evidence (was):** Same principal could match and finalize; match had no FinancialAuditLog.  
2. **Current:** `BankReconciliation.last_matched_by` / `last_matched_at`; `update_reconciliation_matches` audits `match_reconciliation`; `finalize_bank_reconciliation` rejects when finalizer equals last matcher. Migration `0025_bankreconciliation_match_sod`.  
3. **Class:** Accounting-control  

---

## CH-ENT-008 — Medium — Remittance desk 403 vs nav — **Remediated (2026-11-29)**

1. **Current:** `dashboard.views.cutoff` GET uses `_can_view_remittance_desk` (`manage_finances` | `run_cutoff` | `view_dashboard_finance`); POST snapshot stays `_can_save_cutoff_snapshot`. Tests: `dashboard.tests` cutoff readonly district pastor/secretary cases.  
2. **Class:** Workflow  

---

## CH-ENT-009 — Medium — CI and release engineering

1. **Evidence:** `.github/workflows/ci.yml` `on.push/pull_request` branches `main|master|develop`; coverage `--fail-under=50`; `dependency-audit` `continue-on-error: true`; `deploy-production.yml` is a manual placeholder.  
2. **Impact:** This feature branch may merge with only local tests; dependency CVEs can ship; no automated prod deploy/rollback.  
3. **Remediation:** PR into `develop`; raise coverage gate gradually; make audit blocking for High CVEs; document manual Render rollback.  
4. **Class:** Ops  

---

## CH-ENT-010 — Medium — Remittance cognitive load — **Remediated (2026-11-29)**

1. **Current:** Shared `includes/remittance_flow_legend.html` on Remittance desk, Settlement desk, and remittance payment form; batch table “Ledger reclass” badge; Post button titled “Post reclass”; home settlement strip links label cash vs ledger.  
2. **Tests:** `dashboard.tests` cutoff legend; `remittance.tests` settlements desk.  
3. **Class:** Usability  

---

## CH-ENT-011 — Low — Unscoped PK helpers

1. **Evidence:** `remittance/selectors.py` `policy_by_pk` / `settlement_by_pk` (~41–42, ~231–232). Callers currently re-check scope (`remittance/views.py` ~208–220, ~467–489). Safer pattern: `members/selectors.py` scoped get.  
2. **Remediation:** Scoped selectors; cross-tenant PK tests.  
3. **Class:** Security (footgun)  

---

## CH-ENT-012 — Low — CSRF test breadth

1. **Evidence:** `CsrfViewMiddleware` in `church_system/settings/base.py` ~157–183; no `csrf_exempt` hits in this review; focused public CSRF test in `sitecontrol/tests_marketing.py`. Writes use `@require_POST` (e.g. approve/reject).  
2. **Remediation:** `Client(enforce_csrf_checks=True)` on finance, MFA, church switch.  
3. **Class:** Security (tests)  

---

## CH-ENT-013 — Medium — Python-only audit immutability

1. **Evidence:** `FinancialAuditLog` / `AuditEvent` override save/delete. No DB trigger in inspected migrations.  
2. **Impact:** DBA or `QuerySet.update/delete` can break hash chain without UI.  
3. **Remediation:** PostgreSQL REVOKE + triggers if board requires; accept Python-only for pilot with access control. **Migration + DBA approval.**  
4. **Class:** Accounting-control  

---

## CH-ENT-014 — Medium — Render blueprint gaps

1. **Evidence:** `render.yaml` has no `MFA_ENCRYPTION_KEY` (grep empty). Production settings require the key (`church_system/settings/production.py` ~99–114). Media defaults to filesystem; no Disk in blueprint.  
2. **Impact:** Fresh Render deploy fails closed on MFA **or** succeeds with ephemeral uploads if key is injected but disk is not.  
3. **Remediation:** Document required env; add Disk or S3; never commit secrets.  
4. **Class:** Ops  

---

## CH-ENT-015 — Low — Empty state / page-shell inconsistency

1. **Evidence:** Shared `templates/includes/empty_state.html`; many lists still `text-muted`. ~26 `page-shell` vs ~100 `page-container`.  
2. **Class:** Usability / technical debt  

---

## CH-ENT-016 — Medium — Report N+1 risk

1. **Evidence:** `reports/services.py` welfare-per-church; `budgets/services.py` `_account_actual` per line. No `assertNumQueries`. KL-QA-01.  
2. **Confidence:** Strongly Indicated (pattern, not measured latency).  
3. **Class:** Performance  

---

## CH-ENT-017 — Low — 403 content

1. **Evidence:** `templates/403.html`; `church_system/urls.py` `handler403`.  
2. **Remediation:** Safe message: required action class + “switch church” + dashboard link. Do not leak permission codenames to members.  
3. **Class:** Usability  

---

## CH-ENT-018 — Low — Accessibility leftovers

1. **Evidence:** Skip-link in `templates/base.html`; portal navbar titles without `aria-label`; some reports/audit filters render widgets without `id`/`for`.  
2. **Class:** Accessibility  

---

## CH-ENT-019 — Informational — UNION/GC settlement

Current: drafts stay review-only; posting raises policy error. Recommended only with CoA design. Not a defect.

---

## CH-ENT-020 — Informational — No card processor

Billing is payment-reference. Do not add a gateway in the first remediation phase.

---

## CH-ENT-021 — Low — Invariants §16 stale vs register FIXED

`docs/SECURITY_AUTHORIZATION_INVARIANTS.md` ~657–659 vs register CH-SEC-014/016 FIXED. Reconcile.

---

## CH-ENT-022 — Medium — Restore/Beat unverified — **Remediated (2026-11-29)**

1. **VPS evidence:** `restore_drill` log `drill_20261129_145529.json`; fresh `backup_database --verify` (`churchhub_20261129_150029.sql.gz`); `CHURCHHUB_BACKUP_OFFSITE=managed` in `.env`; `vps_hardening_check.sh` fail=0.  
2. **Follow-up:** Confirm Celery Beat daily backup task succeeds with same `.env`; prefer real offsite (rclone) if `managed` is attestation-only.  

---

## Historical Highs (not re-opened without new evidence)

Treat CH-SEC-001 through CH-SEC-022 (except P2) and L1–L4 as **FIXED in code at inspection**, per `docs/SECURITY_FINDINGS_REGISTER.md` plus media/MFA/tenancy tests cited in the assessment. Re-test on staging before GA rather than assuming git equals production.
