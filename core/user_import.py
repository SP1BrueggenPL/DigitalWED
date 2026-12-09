"""Import zbiorczy użytkowników z pliku Excel (.xlsx): dodaje nowe konta i aktualizuje istniejące."""
import io
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render

from .accounts import LOGIN_HELP, LOGIN_RE, generate_login, generate_password, normalize_login
from .models import UserProfile
from .permissions import is_admin
from .user_admin_views import FIXED_GROUPS

MAX_ROWS = 2000
MAX_SIZE = 5 * 1024 * 1024

# nagłówek w pliku (po normalizacji) -> pole
HEADERS = {
    'imie i nazwisko': 'full_name', 'imie nazwisko': 'full_name', 'nazwisko i imie': 'full_name_rev',
    'imie': 'first_name', 'nazwisko': 'last_name',
    'email': 'email', 'e-mail': 'email', 'mail': 'email', 'adres e-mail': 'email', 'adres email': 'email',
    'login': 'login', 'nazwa uzytkownika': 'login', 'uzytkownik': 'login',
    'haslo': 'password', 'haslo startowe': 'password',
    'grupy': 'groups', 'grupa': 'groups', 'role': 'groups', 'rola': 'groups',
    # tylko do odnalezienia kont założonych jeszcze na numer chip
    'chip': 'chip', 'numer chip': 'chip', 'nr chip': 'chip', 'numer chipa': 'chip', 'nr chipa': 'chip',
}
_PL = str.maketrans('ąćęłńóśźż', 'acelnoszz')


def _norm(value):
    return re.sub(r'\s+', ' ', str(value or '').replace('*', '').strip().lower().translate(_PL))


def _text(value):
    """Wartość komórki jako tekst; liczby całkowite bez „.0”."""
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _group_lookup():
    """Nazwy grup akceptowane w pliku: pełne oraz skrócone (np. „Elektrycy”)."""
    lookup = {}
    for g in Group.objects.filter(name__in=FIXED_GROUPS):
        lookup[_norm(g.name)] = g
        if ' - ' in g.name:
            lookup[_norm(g.name.split(' - ', 1)[1])] = g
    return lookup


def _find(login, email, chip):
    """Istniejące konto dla wiersza: po chipie, potem po e-mailu, potem po loginie."""
    if chip:
        p = UserProfile.objects.select_related('user').filter(chip_number=chip).first()
        u = p.user if p else User.objects.filter(username=f'chip_{chip}').first()
        if u:
            return u
    if email:
        found = list(User.objects.filter(email__iexact=email)[:2])
        if len(found) == 1:
            return found[0]
    if login:
        return User.objects.filter(username__iexact=login).first()
    return None


def _import(rows, overwrite_passwords=False):
    """rows: iterator krotek z arkusza. Zwraca listę wyników (słowniki) w kolejności wierszy."""
    header = None
    for header in rows:
        if any(c not in (None, '') for c in header):
            break
    if not header:
        raise ValueError('Plik jest pusty.')
    cols = {}
    for idx, cell in enumerate(header):
        field = HEADERS.get(_norm(cell))
        if field and field not in cols:
            cols[field] = idx
    if not ({'login', 'email', 'chip', 'first_name', 'last_name', 'full_name', 'full_name_rev'} & set(cols)):
        raise ValueError('Nie rozpoznano nagłówków w pierwszym wierszu. Pobierz szablon i użyj jego nagłówków.')

    groups = _group_lookup()
    results, seen = [], set()

    def get(row, field):
        i = cols.get(field)
        return _text(row[i]) if i is not None and i < len(row) else ''

    for n, row in enumerate(rows, start=2):
        if n > MAX_ROWS:
            results.append({'n': n, 'kto': '', 'status': 'error', 'opis': f'Przerwano – plik ma więcej niż {MAX_ROWS} wierszy.'})
            break
        if not any(c not in (None, '') for c in row):
            continue
        first, last = get(row, 'first_name'), get(row, 'last_name')
        full = get(row, 'full_name')
        if full and not (first or last):
            first, _, last = full.partition(' ')
        rev = get(row, 'full_name_rev')
        if rev and not (first or last):
            last, _, first = rev.partition(' ')
        first, last = first.strip(), last.strip()
        email, chip = get(row, 'email'), get(row, 'chip')
        login = normalize_login(get(row, 'login'))
        password = get(row, 'password')
        res = {'n': n, 'kto': f'{first} {last}'.strip() or login or email or chip, 'login': '', 'haslo': ''}
        results.append(res)

        problems = []
        if len(first) > 150 or len(last) > 150:
            problems.append('imię lub nazwisko za długie')
        if email:
            try:
                validate_email(email)
            except ValidationError:
                problems.append(f'niepoprawny e-mail „{email}”')
        if login and not LOGIN_RE.match(login):
            problems.append(f'niepoprawny login „{login}” ({LOGIN_HELP})')
        row_groups = []
        for name in re.split(r'[;,\n]+', get(row, 'groups')):
            if not name.strip():
                continue
            g = groups.get(_norm(name))
            if g is None:
                problems.append(f'nieznana grupa „{name.strip()}”')
            elif g not in row_groups:
                row_groups.append(g)

        user = None if problems else _find(login, email, chip)
        if not problems:
            if user is not None and user.pk in seen:
                problems.append('ta osoba występuje w pliku więcej niż raz')
            if login and User.objects.filter(username__iexact=login).exclude(pk=getattr(user, 'pk', None)).exists():
                problems.append(f'login „{login}” jest już zajęty przez inne konto')
            if user is None and not login:
                login = generate_login(first, last)
                if not login:
                    problems.append('brak loginu oraz imienia i nazwiska, z których można go utworzyć')
        if problems:
            res.update(status='error', opis='; '.join(problems))
            continue

        try:
            with transaction.atomic():
                changes = []
                new = user is None
                if new:
                    user = User(username=login)
                else:
                    # konta założone na numer chip dostają normalny login
                    if not login and user.username.startswith('chip_'):
                        login = generate_login(first or user.first_name, last or user.last_name)
                    if login and login != user.username:
                        user.username = login
                        changes.append('login')
                for attr, value, name in (('first_name', first, 'imię'), ('last_name', last, 'nazwisko'), ('email', email, 'e-mail')):
                    if value and getattr(user, attr) != value:
                        setattr(user, attr, value)
                        if not new:
                            changes.append(name)

                set_pw = None
                if new or not user.has_usable_password():
                    set_pw = password or generate_password()
                elif password and overwrite_passwords:
                    set_pw = password
                if set_pw:
                    if password:
                        validate_password(set_pw, user)
                    user.set_password(set_pw)
                    if not new:
                        changes.append('hasło')
                user.save()

                if row_groups and (new or set(user.groups.all()) != set(row_groups)):
                    user.groups.set(row_groups)
                    if not new:
                        changes.append('grupy')
                if set_pw:
                    profile, _ = UserProfile.objects.get_or_create(user=user)
                    profile.must_change_password = True
                    profile.auth_code, profile.auth_code_set = '', False
                    profile.save()
                elif new:
                    UserProfile.objects.get_or_create(user=user)
        except ValidationError as e:
            res.update(status='error', opis='hasło z pliku odrzucone: ' + ' '.join(e.messages))
            continue

        seen.add(user.pk)
        res['login'] = user.username
        if set_pw:
            res['haslo'] = 'z pliku' if password else set_pw
        if new:
            res.update(status='added', opis=', '.join(g.name for g in row_groups) or 'brak grup')
        elif changes:
            res.update(status='updated', opis='zmieniono: ' + ', '.join(changes))
        else:
            res.update(status='same', opis='bez zmian')
    return results


@login_required
@user_passes_test(is_admin)
def user_import(request):
    ctx = {'grupy': FIXED_GROUPS}
    if request.method == 'POST':
        f = request.FILES.get('plik')
        if not f:
            messages.error(request, 'Wybierz plik Excel (.xlsx).')
        elif not f.name.lower().endswith('.xlsx'):
            messages.error(request, 'Obsługiwany jest tylko format .xlsx (Excel).')
        elif f.size > MAX_SIZE:
            messages.error(request, 'Plik jest za duży (limit 5 MB).')
        else:
            try:
                from openpyxl import load_workbook
                wb = load_workbook(io.BytesIO(f.read()), read_only=True, data_only=True)
                results = _import(wb.worksheets[0].iter_rows(values_only=True),
                                  overwrite_passwords=bool(request.POST.get('nadpisz_hasla')))
                order = {'error': 0, 'added': 1, 'updated': 2, 'same': 3}
                ctx.update(
                    wynik=True,
                    results=sorted(results, key=lambda r: (order[r['status']], r['n'])),
                    licz={k: sum(1 for r in results if r['status'] == k) for k in order},
                    sa_hasla=any(r['haslo'] and r['haslo'] != 'z pliku' for r in results),
                )
            except ValueError as e:
                messages.error(request, str(e))
            except Exception:
                messages.error(request, 'Nie udało się odczytać pliku. Upewnij się, że to poprawny plik .xlsx.')
    resp = render(request, 'core/user_import.html', ctx)
    resp['Cache-Control'] = 'no-store'  # wynik może zawierać hasła startowe
    return resp


@login_required
@user_passes_test(is_admin)
def user_import_template(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Użytkownicy'
    ws.append(['Imię', 'Nazwisko', 'E-mail', 'Login', 'Hasło', 'Grupy'])
    ws.append(['Jan', 'Przykładowy', 'jan.przykladowy@example.com', 'jan.przykladowy', '', 'Kotłownia - Elektrycy; Engineering'])
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, width in zip('ABCDEF', (18, 24, 34, 24, 20, 48)):
        ws.column_dimensions[col].width = width
    info = wb.create_sheet('Instrukcja')
    for line in (
        'Wypełnij arkusz „Użytkownicy” – jeden wiersz to jedna osoba. Wiersz przykładowy usuń.',
        'Login: małe litery bez polskich znaków, cyfry oraz . _ - @. Puste pole = login imie.nazwisko utworzony automatycznie.',
        'Hasło: puste pole = losowe hasło startowe, pokazane raz na stronie z wynikiem importu.',
        'Każdy, komu import nadał hasło, musi je zmienić przy pierwszym logowaniu.',
        'Grupy oddziel średnikiem lub przecinkiem. Puste pole = grupy bez zmian (nowa osoba: brak grup).',
        'Osoby już istniejące są aktualizowane, nie dublowane. Konto jest rozpoznawane po e-mailu lub loginie.',
        'Konta założone wcześniej na numer chip: dodaj kolumnę „Chip” z dawnym numerem, aby je odnaleźć.',
        'Puste pola nie kasują danych istniejącego konta.',
        '',
        'Dostępne grupy:',
        *FIXED_GROUPS,
    ):
        info.append([line])
    info.column_dimensions['A'].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = 'attachment; filename="import_uzytkownikow_szablon.xlsx"'
    return resp
