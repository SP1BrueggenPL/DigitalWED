from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
import logging
from django.contrib.auth import authenticate, login
from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib import messages
from django import forms
from .accounts import normalize_login, is_locked, register_failure, clear_failures
from .models import UserProfile
from .permissions import GROUP_MECHANICY, GROUP_ELEKTRYCY, is_admin
from django.utils.http import url_has_allowed_host_and_scheme

logger = logging.getLogger(__name__)


class ZmienHasloForm(forms.Form):
    haslo_nowe = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autofocus': True}),
        label='Nowe hasło',
    )
    haslo_powtorz = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control'}),
        label='Powtórz nowe hasło',
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_haslo_nowe(self):
        pw = self.cleaned_data['haslo_nowe']
        validate_password(pw, self.user)
        if self.user is not None and self.user.check_password(pw):
            raise forms.ValidationError('Nowe hasło musi być inne niż dotychczasowe.')
        return pw

    def clean(self):
        cd = super().clean()
        if cd.get('haslo_nowe') and cd.get('haslo_nowe') != cd.get('haslo_powtorz'):
            raise forms.ValidationError('Hasła się nie zgadzają.')
        return cd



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


def _legacy_admin(login_name, secret):
    """Przejściowo: administrator bez ustawionego hasła loguje się ostatni raz
    numerem chip i dawnym kodem autoryzacyjnym, po czym musi ustawić hasło."""
    profile = (UserProfile.objects.select_related('user')
               .filter(chip_number=login_name, auth_code_set=True).first())
    if not profile:
        return None
    user = profile.user
    if user.has_usable_password() or not user.is_active or not is_admin(user):
        return None
    if not check_password(secret, profile.auth_code):
        return None
    profile.must_change_password = True
    profile.save(update_fields=['must_change_password'])
    return user


def login_view(request):
    """Logowanie loginem i hasłem."""
    if request.user.is_authenticated:
        return redirect('dashboard')
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if not _safe_next(request, next_url):
        next_url = ''
    error = None
    login_name = ''
    if request.method == 'POST':
        login_name = normalize_login(request.POST.get('username'))
        password = request.POST.get('password', '')
        if not login_name or not password:
            error = 'Podaj login i hasło.'
        elif is_locked(request, login_name):
            error = 'Zbyt wiele nieudanych prób. Spróbuj ponownie za 15 minut.'
        else:
            existing = User.objects.filter(username__iexact=login_name).first()
            user = authenticate(request, username=existing.username if existing else login_name, password=password)
            if user is None:
                user = _legacy_admin(login_name, password)
            if user is not None:
                clear_failures(request, login_name)
                login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                return redirect(next_url or 'dashboard')
            register_failure(request, login_name)
            logger.warning('Nieudane logowanie: %s', login_name)
            error = 'Nieprawidłowy login lub hasło.'
    return render(request, 'core/login.html', {'error': error, 'next': next_url, 'login_name': login_name})


@login_required
def dashboard(request):
    user = request.user
    if user.is_superuser:
        processes = ALL_PROCESSES
    else:
        user_groups = set(user.groups.values_list('name', flat=True))
        processes = [p for p in ALL_PROCESSES if p['group'] in user_groups]
    return render(request, 'core/dashboard.html', {'processes': processes})


@login_required
def zmien_haslo(request):
    if request.method == 'POST':
        form = ZmienHasloForm(request.POST, user=request.user)
        if form.is_valid():
            request.user.set_password(form.cleaned_data['haslo_nowe'])
            request.user.save()
            profile, _ = UserProfile.objects.get_or_create(user=request.user)
            profile.must_change_password = False
            profile.auth_code, profile.auth_code_set = '', False
            profile.save()
            from django.contrib.auth import update_session_auth_hash
            update_session_auth_hash(request, request.user)
            messages.success(request, 'Hasło zostało zmienione. Możesz teraz korzystać z platformy.')
            return redirect('dashboard')
    else:
        form = ZmienHasloForm(user=request.user)
    wymuszona = bool(getattr(getattr(request.user, 'profile', None), 'must_change_password', False))
    return render(request, 'core/zmien_haslo.html', {'form': form, 'wymuszona': wymuszona})
