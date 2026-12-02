# Internationalization pilot (Current)

## Settings

- `USE_I18N` / `USE_L10N` on
- `LANGUAGES`: English (`en`), French (`fr`)
- `LOCALE_PATHS`: `locale/`
- `LocaleMiddleware` enabled
- URL: `POST /i18n/setlang/` (Django built-in)

## Pilot strings

Month-close checklist labels in `remittance/month_close.py` use `gettext_lazy`.

Treasury shortcuts in `templates/dashboard/includes/treasury_flow_strip.html` use `{% trans %}`.

## Maintainer workflow

```bash
# Extract strings (requires GNU gettext on PATH)
python manage.py makemessages -l fr -l en --ignore=venv

# After editing locale/fr/LC_MESSAGES/django.po
python manage.py compilemessages
```

## Scope

**Current:** infrastructure + remittance month-close + treasury strip.  
**Next:** reports chrome, member-facing portal, validation messages.