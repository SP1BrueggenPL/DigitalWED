from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User, Group
from django.contrib import messages
from django import forms
from .models import UserProfile, Klaster
from .permissions import is_admin as _staff_only, GROUP_MECHANICY, GROUP_ELEKTRYCY


def _fc(widget=None, **kwargs):
    w = widget or forms.TextInput
    return w(attrs={'class': 'form-control', **kwargs})


# ── FORMULARZE ────────────────────────────────────────────────

FIXED_GROUPS = ('Administrator', GROUP_MECHANICY, GROUP_ELEKTRYCY, 'Engineering', 'Laboratory')


class _AccountForm(forms.Form):
    first_name  = forms.CharField(max_length=150, label='Imię', required=False, widget=_fc())
    last_name   = forms.CharField(max_length=150, label='Nazwisko', required=False, widget=_fc())
    email       = forms.EmailField(label='E-mail', required=False, widget=_fc(forms.EmailInput))
    chip_number = forms.CharField(max_length=20, label='Numer chip', help_text='Numer chip służy do logowania.',
                                  widget=_fc(placeholder='np. 12345', autocomplete='off'))
    groups = forms.ModelMultipleChoiceField(
        queryset=Group.objects.filter(name__in=FIXED_GROUPS),
        required=False,
        label='Grupy',
        widget=forms.CheckboxSelectMultiple,
    )

    edit_user = None

    def clean_chip_number(self):
        chip = self.cleaned_data['chip_number'].strip()
        qs = UserProfile.objects.filter(chip_number=chip)
        if self.edit_user is not None:
            qs = qs.exclude(user=self.edit_user)
        if qs.exists():
            raise forms.ValidationError('Użytkownik z tym numerem chip już istnieje.')
        return chip


class UserCreateForm(_AccountForm):
    pass


class UserEditForm(_AccountForm):
    is_active = forms.BooleanField(required=False, label='Konto aktywne')

    def __init__(self, *args, edit_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.edit_user = edit_user


def create_chip_user(chip, first_name='', last_name='', email=''):
    """Nowe konto logowane numerem chip (bez hasła)."""
    username, i = f'chip_{chip}', 1
    while User.objects.filter(username=username).exists():
        i += 1
        username = f'chip_{chip}_{i}'
    u = User(username=username, first_name=first_name, last_name=last_name, email=email)
    u.set_unusable_password()
    u.save()
    UserProfile.objects.create(user=u, chip_number=chip, must_change_password=False)
    return u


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
            u = create_chip_user(cd['chip_number'], cd['first_name'], cd['last_name'], cd['email'])
            u.groups.set(cd['groups'])
            messages.success(request, f'Użytkownik {u.get_full_name() or u.username} utworzony. Logowanie numerem chip: {cd["chip_number"]}.')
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
    profile, _ = UserProfile.objects.get_or_create(user=u)
    if request.method == 'POST':
        form = UserEditForm(request.POST, edit_user=u)
        if form.is_valid():
            cd = form.cleaned_data
            if u == request.user and not cd['is_active']:
                form.add_error('is_active', 'Nie możesz dezaktywować własnego konta.')
            else:
                u.first_name = cd['first_name']
                u.last_name  = cd['last_name']
                u.email      = cd['email']
                u.is_active  = cd['is_active']
                u.save()
                u.groups.set(cd['groups'])
                profile.chip_number = cd['chip_number']
                profile.save()
                messages.success(request, f'Użytkownik {u.get_full_name() or u.username} zaktualizowany.')
                return redirect('user_list')
    else:
        form = UserEditForm(edit_user=u, initial={
            'first_name':  u.first_name,
            'last_name':   u.last_name,
            'email':       u.email,
            'chip_number': profile.chip_number,
            'groups':      u.groups.filter(name__in=FIXED_GROUPS),
            'is_active':   u.is_active,
        })
    return render(request, 'core/user_form.html', {
        'form': form,
        'action': f'Edytuj: {u.get_full_name() or u.username}',
        'edit_user': u,
    })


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
