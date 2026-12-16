"""Ograniczenie liczby nieudanych prób logowania oraz hasło startowe administratorów."""
from django.core.cache import cache

MAX_FAILS = 20          # nieudanych prób z jednego adresu IP
MAX_FAILS_ACCOUNT = 5   # nieudanych haseł na jedno konto administratora
LOCK_SECONDS = 15 * 60

# Hash hasła startowego administratora (samo hasło nie jest zapisane w kodzie).
# Działa tylko dla konta administratora, które nie ma jeszcze własnego hasła,
# i tylko po to, by od razu ustawić własne.
ADMIN_START_HASH = 'pbkdf2_sha256$1200000$QVVyZOfQN07hvqB5xFU38A$Tzc896OBQOreBf/6HsR2eTtqsyaxgTGTLSR9HvNwXcA='


def _key(request):
    ip = (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()
    ip = ip.rsplit(':', 1)[0] if ip.count(':') == 1 else ip  # Azure dokleja port do adresu IPv4
    return f'loginfail:ip:{ip}'


def _limits(request, account):
    out = [(_key(request), MAX_FAILS)]
    if account is not None:
        out.append((f'loginfail:acc:{account}', MAX_FAILS_ACCOUNT))
    return out


def is_locked(request, account=None):
    return any((cache.get(k) or 0) >= limit for k, limit in _limits(request, account))


def register_failure(request, account=None):
    for k, _ in _limits(request, account):
        cache.set(k, (cache.get(k) or 0) + 1, LOCK_SECONDS)


def clear_failures(account):
    cache.delete(f'loginfail:acc:{account}')
