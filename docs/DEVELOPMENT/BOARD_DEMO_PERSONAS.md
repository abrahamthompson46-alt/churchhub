# Board demo personas (Current)

Idempotent management command for **maker–checker** remittance demos.

## Command

```bash
python manage.py seed_board_demo_personas
python manage.py seed_board_demo_personas --church-code TC01

With no `--church-code`, prefers a church whose name contains **DEMO**, else the first church by code.
```

Creates (if missing):

| Username | Role | Use in demo |
|----------|------|-------------|
| `board.treasurer` | Church treasury | Record remittance (maker) |
| `board.checker` | Local pastor | Approve journal (checker) |
| `board.district` | District treasury | Confirm inbound bank receipt |

Default password: `BoardDemo2026!` (rotate on production pilots).

## Live path

1. **Remittance desk** (`/dashboard/cutoff/`) — month-close wizard; `?step=bank_remit` highlights a step.
2. Record remittance as `board.treasurer`.
3. **Pending approvals** as `board.checker`.
4. **Settlement desk** inbound row as `board.district` (not the maker).

## Related

- `remittance/month_close.py` — checklist states and `actor_hint` when the viewer cannot confirm inbound receipt.
- `docs/VPS_RELEASE_WAVE.md` — deploy after template/CSS changes.