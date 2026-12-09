"""Ograniczenie liczby nieudanych prób logowania."""
from django.core.cache import cache

MAX_FAILS = 20          # nieudanych prób z jednego adresu IP
LOCK_SECONDS = 15 * 60


def _key(request):
    ip = (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()
    ip = ip.rsplit(':', 1)[0] if ip.count(':') == 1 else ip  # Azure dokleja port do adresu IPv4
    return f'loginfail:ip:{ip}'


def is_locked(request):
    return (cache.get(_key(request)) or 0) >= MAX_FAILS


def register_failure(request):
    k = _key(request)
    cache.set(k, (cache.get(k) or 0) + 1, LOCK_SECONDS)
