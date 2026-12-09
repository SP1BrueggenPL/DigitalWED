from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
import logging
from django.contrib.auth import login
from .accounts import is_locked, register_failure
from .models import UserProfile
from .permissions import GROUP_MECHANICY, GROUP_ELEKTRYCY
from django.utils.http import url_has_allowed_host_and_scheme

logger = logging.getLogger(__name__)


ALL_PROCESSES = [
    {
        'id': 'kotlownia',
        'name': 'Nadzór nad kotłownią',
        'doc_number': 'CD-00001498-4',
        'description': 'Formularz kontroli stanu technicznego kotłowni: zapasy surowców, urządzenia kotłowe, analiza laboratoryjna wody.',
        'url': 'kotlownia:list',
        'group': GROUP_MECHANICY,
        'icon': '🔥',
    },
    {
        'id': 'elektryk',
        'name': 'Obsługa kotłowni – kontrola dzienna elektryka',
        'doc_number': 'CD-00001499',
        'description': 'Dzienna kontrola kotłowni przez elektryka: sól zmiękczająca, Eurocept, kolektor C.O., liczniki oraz rejestr wpisów.',
        'url': 'elektryk:form',
        'group': GROUP_ELEKTRYCY,
        'icon': '⚡',
    },
]


def _safe_next(request, url):
    return bool(url) and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()})


def login_view(request):
    """Logowanie samym numerem chip."""
    if request.user.is_authenticated:
        return redirect('dashboard')
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if not _safe_next(request, next_url):
        next_url = ''
    error = None
    if request.method == 'POST':
        chip = request.POST.get('chip_number', '').strip()
        if not chip:
            error = 'Podaj numer chip.'
        elif is_locked(request):
            error = 'Zbyt wiele nieudanych prób. Spróbuj ponownie za 15 minut.'
        else:
            profile = UserProfile.objects.select_related('user').filter(chip_number=chip).first()
            if profile and profile.user.is_active:
                login(request, profile.user, backend='django.contrib.auth.backends.ModelBackend')
                return redirect(next_url or 'dashboard')
            if profile:
                error = 'Konto jest nieaktywne. Skontaktuj się z administratorem.'
            else:
                register_failure(request)
                logger.warning('Nieudane logowanie: nieznany numer chip')
                error = 'Nieznany numer chip.'
    return render(request, 'core/login.html', {'error': error, 'next': next_url})


@login_required
def dashboard(request):
    user = request.user
    if user.is_superuser:
        processes = ALL_PROCESSES
    else:
        user_groups = set(user.groups.values_list('name', flat=True))
        processes = [p for p in ALL_PROCESSES if p['group'] in user_groups]
    return render(request, 'core/dashboard.html', {'processes': processes})
