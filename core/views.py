from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
import logging
from django.contrib.auth import login
from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .accounts import ADMIN_START_HASH, is_locked, register_failure, clear_failures
from .models import UserProfile
from .permissions import GROUP_MECHANICY, GROUP_ELEKTRYCY, is_admin
from django.utils.http import url_has_allowed_host_and_scheme

logger = logging.getLogger(__name__)

LOCKED_MSG = 'Zbyt wiele nieudanych prób. Spróbuj ponownie za 15 minut.'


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


def _finish_login(request, user):
    next_url = request.session.pop('login_next', '')
    for k in ('login_admin_id', 'login_admin_setpw'):
        request.session.pop(k, None)
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return redirect(next_url if _safe_next(request, next_url) else 'dashboard')


def login_view(request):
    """Logowanie numerem chip. Konto administratora dodatkowo wymaga hasła."""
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
            error = LOCKED_MSG
        else:
            profile = UserProfile.objects.select_related('user').filter(chip_number=chip).first()
            if profile and profile.user.is_active:
                request.session['login_next'] = next_url
                if is_admin(profile.user):
                    request.session['login_admin_id'] = profile.user.pk
                    request.session.pop('login_admin_setpw', None)
                    return redirect('login_haslo')
                return _finish_login(request, profile.user)
            if profile:
                error = 'Konto jest nieaktywne. Skontaktuj się z administratorem.'
            else:
                register_failure(request)
                logger.warning('Nieudane logowanie: nieznany numer chip')
                error = 'Nieznany numer chip.'
    return render(request, 'core/login.html', {'error': error, 'next': next_url})


def _pending_admin(request):
    """Administrator, który podał numer chip i jest w trakcie logowania hasłem."""
    user = User.objects.filter(pk=request.session.get('login_admin_id'), is_active=True).first()
    return user if user is not None and is_admin(user) else None


def login_haslo(request):
    """Krok 2 dla administratora: hasło."""
    if request.user.is_authenticated:
        return redirect('dashboard')
    user = _pending_admin(request)
    if user is None:
        return redirect('login')
    error = None
    if request.method == 'POST':
        password = request.POST.get('password', '')
        if is_locked(request, user.pk):
            error = LOCKED_MSG
        elif not password:
            error = 'Podaj hasło.'
        else:
            first_time = not user.has_usable_password()
            ok = check_password(password, ADMIN_START_HASH) if first_time else user.check_password(password)
            if ok:
                clear_failures(user.pk)
                profile, _ = UserProfile.objects.get_or_create(user=user)
                if first_time or profile.must_change_password:
                    request.session['login_admin_setpw'] = True
                    return redirect('login_nowe_haslo')
                return _finish_login(request, user)
            register_failure(request, user.pk)
            logger.warning('Nieudane logowanie administratora: błędne hasło (user id=%s)', user.pk)
            error = 'Nieprawidłowe hasło.'
    return render(request, 'core/login_haslo.html', {'error': error})


def login_nowe_haslo(request):
    """Krok 3 przy pierwszym logowaniu administratora: ustawienie własnego hasła."""
    if request.user.is_authenticated:
        return redirect('dashboard')
    user = _pending_admin(request)
    if user is None or not request.session.get('login_admin_setpw'):
        return redirect('login')
    errors = []
    if request.method == 'POST':
        pw, pw2 = request.POST.get('password', ''), request.POST.get('password2', '')
        if pw != pw2:
            errors = ['Hasła się nie zgadzają.']
        elif check_password(pw, ADMIN_START_HASH) or (user.has_usable_password() and user.check_password(pw)):
            errors = ['Nowe hasło musi być inne niż dotychczasowe.']
        else:
            try:
                validate_password(pw, user)
            except ValidationError as e:
                errors = list(e.messages)
        if not errors:
            user.set_password(pw)
            user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.must_change_password = False
            profile.auth_code, profile.auth_code_set = '', False
            profile.save()
            logger.info('Administrator ustawił własne hasło (user id=%s)', user.pk)
            return _finish_login(request, user)
    return render(request, 'core/login_nowe_haslo.html', {'errors': errors})


@login_required
def dashboard(request):
    user = request.user
    if user.is_superuser:
        processes = ALL_PROCESSES
    else:
        user_groups = set(user.groups.values_list('name', flat=True))
        processes = [p for p in ALL_PROCESSES if p['group'] in user_groups]
    return render(request, 'core/dashboard.html', {'processes': processes})
