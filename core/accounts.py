"""Wspólne narzędzia kont: loginy, hasła startowe, blokada po nieudanych logowaniach."""
import re
import secrets

from django.contrib.auth.models import User
from django.core.cache import cache

LOGIN_RE = re.compile(r'^[a-z0-9][a-z0-9._@-]{2,149}$')
LOGIN_HELP = 'Login: 3–150 znaków, małe litery bez polskich znaków, cyfry oraz . _ - @'
_PL = str.maketrans('ąćęłńóśźż', 'acelnoszz')
_PW_ALPHABET = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789'

MAX_FAILS = 5
LOCK_SECONDS = 15 * 60


def normalize_login(value):
    return str(value or '').strip().lower()


def login_taken(login, exclude=None):
    qs = User.objects.filter(username__iexact=login)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    return qs.exists()


def generate_login(first, last, taken=()):
    """imie.nazwisko (bez polskich znaków), w razie kolizji z kolejnym numerem."""
    parts = [re.sub(r'[^a-z0-9]+', '', p.lower().translate(_PL)) for p in (first, last)]
    base = '.'.join(p for p in parts if p)
    if len(base) < 3:
        return ''
    base, cand, i = base[:140], base[:140], 1
    while cand in taken or login_taken(cand):
        i += 1
        cand = f'{base}{i}'
    return cand


def generate_password(length=12):
    while True:
        pw = ''.join(secrets.choice(_PW_ALPHABET) for _ in range(length))
        if any(c.isdigit() for c in pw) and any(c.islower() for c in pw) and any(c.isupper() for c in pw):
            return pw


# ── blokada po nieudanych próbach logowania ──────────────────────────
def _keys(request, login):
    ip = (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()
    ip = ip.rsplit(':', 1)[0] if ip.count(':') == 1 else ip  # Azure dokleja port do adresu IPv4
    return [(f'loginfail:u:{login}', MAX_FAILS), (f'loginfail:ip:{ip}', MAX_FAILS * 4)]


def is_locked(request, login):
    return any((cache.get(k) or 0) >= limit for k, limit in _keys(request, login))


def register_failure(request, login):
    for k, _ in _keys(request, login):
        cache.set(k, (cache.get(k) or 0) + 1, LOCK_SECONDS)


def clear_failures(request, login):
    cache.delete(_keys(request, login)[0][0])
