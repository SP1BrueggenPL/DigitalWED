from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User, Group
from django.contrib import messages
from django import forms
from django.contrib.auth.password_validation import validate_password
from .models import UserProfile, Klaster
from .accounts import LOGIN_RE, LOGIN_HELP, normalize_login, login_taken, generate_password
from .permissions import is_admin as _staff_only, GROUP_MECHANICY, GROUP_ELEKTRYCY


def _fc(widget=None, **kwargs):
    w = widget or forms.TextInput
    return w(attrs={'class': 'form-control', **kwargs})


# ── FORMULARZE ────────────────────────────────────────────────

FIXED_GROUPS = ('Administrator', GROUP_MECHANICY, GROUP_ELEKTRYCY, 'Engineering', 'Laboratory')


class _AccountForm(forms.Form):
    username   = forms.CharField(max_length=150, label='Login', help_text=LOGIN_HELP,
                                 widget=_fc(autocomplete='off', autocapitalize='none'))
    first_name = forms.CharField(max_length=150, label='Imię', required=False, widget=_fc())
    last_name  = forms.CharField(max_length=150, label='Nazwisko', required=False, widget=_fc())
    email      = forms.EmailField(label='E-mail', required=False, widget=_fc(forms.EmailInput))
    groups = forms.ModelMultipleChoiceField(
        queryset=Group.objects.filter(name__in=FIXED_GROUPS),
        required=False,
        label='Grupy',
        widget=forms.CheckboxSelectMultiple,
    )

    edit_user = None

    def clean_username(self):
        login = normalize_login(self.cleaned_data['username'])
        if not LOGIN_RE.match(login):
            raise forms.ValidationError(LOGIN_HELP)
        if login_taken(login, exclude=self.edit_user):
            raise forms.ValidationError('Użytkownik z tym loginem już istnieje.')
        return login

    def _tmp_user(self):
        cd = self.cleaned_data
        return User(username=cd.get('username', ''), first_name=cd.get('first_name', ''),
                    last_name=cd.get('last_name', ''), email=cd.get('email', ''))


class UserCreateForm(_AccountForm):
    password = forms.CharField(
        label='Hasło startowe', required=False,
        help_text='Zostaw puste, aby wygenerować losowe hasło (zostanie pokazane raz po zapisaniu). '
                  'Użytkownik zmieni je przy pierwszym logowaniu.',
        widget=_fc(autocomplete='new-password'))

    field_order = ['username', 'first_name', 'last_name', 'email', 'password', 'groups']

    def clean(self):
        cd = super().clean()
        if cd.get('password'):
            try:
                validate_password(cd['password'], self._tmp_user())
            except forms.ValidationError as e:
                self.add_error('password', e)
        return cd


class UserEditForm(_AccountForm):
    is_active = forms.BooleanField(required=False, label='Konto aktywne')

    def __init__(self, *args, edit_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.edit_user = edit_user


class PasswordResetForm(forms.Form):
    password  = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}), label='Nowe hasło',
                                help_text='Co najmniej 10 znaków, nie same cyfry, nie popularne hasło.')
    password2 = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}), label='Powtórz hasło')
    must_change = forms.BooleanField(required=False, initial=True, label='Wymagaj zmiany hasła przy następnym logowaniu')

    def __init__(self, *args, target=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.target = target

    def clean_password(self):
        pw = self.cleaned_data['password']
        validate_password(pw, self.target)
        return pw

    def clean(self):
        cd = super().clean()
        if cd.get('password') and cd.get('password') != cd.get('password2'):
            raise forms.ValidationError('Hasła się nie zgadzają.')
        return cd


class KlasterForm(forms.ModelForm):
    class Meta:
        model = Klaster
        fields = ['nazwa', 'opis', 'grupy']
        widgets = {
            'nazwa': forms.TextInput(attrs={'class': 'form-control'}),
            'opis':  forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'grupy': forms.CheckboxSelectMultiple,
        }
        labels = {
            'nazwa': 'Nazwa klastra',
            'opis':  'Opis (opcjonalnie)',
            'grupy': 'Role w klastrze',
        }


# ── WIDOKI UŻYTKOWNIKÓW ───────────────────────────────────────

@login_required
@user_passes_test(_staff_only)
def user_list(request):
    users = User.objects.select_related('profile').prefetch_related('groups').order_by('last_name', 'first_name', 'username')
    klastry = Klaster.objects.prefetch_related('grupy').all()
    return render(request, 'core/user_list.html', {'users': users, 'klastry': klastry})


@login_required
@user_passes_test(_staff_only)
def user_create(request):
    if request.method == 'POST':
        form = UserCreateForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            password = cd['password'] or generate_password()
            u = User.objects.create_user(
                username=cd['username'], password=password,
                first_name=cd['first_name'], last_name=cd['last_name'], email=cd['email'],
            )
            u.groups.set(cd['groups'])
            UserProfile.objects.create(user=u, must_change_password=True)
            if cd['password']:
                messages.success(request, f'Użytkownik „{u.username}" utworzony. Przy pierwszym logowaniu ustawi własne hasło.')
            else:
                messages.success(request, f'Użytkownik „{u.username}" utworzony. Hasło startowe: {password} '
                                          f'— zapisz je teraz, nie będzie pokazane ponownie.')
            return redirect('user_list')
    else:
        form = UserCreateForm()
    return render(request, 'core/user_form.html', {
        'form': form,
        'action': 'Nowy użytkownik',
    })


@login_required
@user_passes_test(_staff_only)
def user_edit(request, pk):
    u = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        form = UserEditForm(request.POST, edit_user=u)
        if form.is_valid():
            cd = form.cleaned_data
            if u == request.user and not cd['is_active']:
                form.add_error('is_active', 'Nie możesz dezaktywować własnego konta.')
            else:
                u.username   = cd['username']
                u.first_name = cd['first_name']
                u.last_name  = cd['last_name']
                u.email      = cd['email']
                u.is_active  = cd['is_active']
                u.save()
                u.groups.set(cd['groups'])
                messages.success(request, f'Użytkownik „{u.username}" zaktualizowany.')
                return redirect('user_list')
    else:
        form = UserEditForm(edit_user=u, initial={
            'username':   u.username,
            'first_name': u.first_name,
            'last_name':  u.last_name,
            'email':      u.email,
            'groups':     u.groups.filter(name__in=FIXED_GROUPS),
            'is_active':  u.is_active,
        })
    return render(request, 'core/user_form.html', {
        'form': form,
        'action': f'Edytuj: {u.username}',
        'edit_user': u,
    })


@login_required
@user_passes_test(_staff_only)
def user_password(request, pk):
    u = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        form = PasswordResetForm(request.POST, target=u)
        if form.is_valid():
            u.set_password(form.cleaned_data['password'])
            u.save()
            profile, _ = UserProfile.objects.get_or_create(user=u)
            profile.must_change_password = form.cleaned_data['must_change'] and u != request.user
            profile.auth_code, profile.auth_code_set = '', False
            profile.save()
            if u == request.user:
                from django.contrib.auth import update_session_auth_hash
                update_session_auth_hash(request, u)
            messages.success(request, f'Hasło użytkownika „{u.username}" zmienione.')
            return redirect('user_list')
    else:
        form = PasswordResetForm(target=u)
    return render(request, 'core/user_form.html', {'form': form, 'action': f'Zmień hasło: {u.username}', 'edit_user': u})


# ── WIDOKI KLASTRÓW ───────────────────────────────────────────

@login_required
@user_passes_test(_staff_only)
def klaster_create(request):
    if request.method == 'POST':
        form = KlasterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, f'Klaster „{form.cleaned_data["nazwa"]}" utworzony.')
            return redirect('user_list')
    else:
        form = KlasterForm()
    return render(request, 'core/klaster_form.html', {'form': form, 'action': 'Nowy klaster'})


@login_required
@user_passes_test(_staff_only)
def klaster_edit(request, pk):
    k = get_object_or_404(Klaster, pk=pk)
    if request.method == 'POST':
        form = KlasterForm(request.POST, instance=k)
        if form.is_valid():
            form.save()
            messages.success(request, f'Klaster „{k.nazwa}" zaktualizowany.')
            return redirect('user_list')
    else:
        form = KlasterForm(instance=k)
    return render(request, 'core/klaster_form.html', {'form': form, 'action': f'Edytuj klaster: {k.nazwa}', 'klaster': k})


@login_required
@user_passes_test(_staff_only)
def klaster_delete(request, pk):
    k = get_object_or_404(Klaster, pk=pk)
    if request.method == 'POST':
        nazwa = k.nazwa
        k.delete()
        messages.success(request, f'Klaster „{nazwa}" usunięty.')
    return redirect('user_list')
