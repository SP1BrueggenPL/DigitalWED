"""Import zbiorczy użytkowników z pliku Excel (.xlsx): dodaje nowe konta i aktualizuje istniejące."""
import io
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render

from .models import UserProfile
from .permissions import is_admin
from .user_admin_views import FIXED_GROUPS, create_chip_user

MAX_ROWS = 2000
MAX_SIZE = 5 * 1024 * 1024

# nagłówek w pliku (po normalizacji) -> pole
HEADERS = {
    'imie i nazwisko': 'full_name', 'imie nazwisko': 'full_name', 'nazwisko i imie': 'full_name_rev',
    'imie': 'first_name', 'nazwisko': 'last_name',
    'email': 'email', 'e-mail': 'email', 'mail': 'email', 'adres e-mail': 'email', 'adres email': 'email',
    'chip': 'chip', 'numer chip': 'chip', 'nr chip': 'chip', 'numer chipa': 'chip', 'nr chipa': 'chip',
    'grupy': 'groups', 'grupa': 'groups', 'role': 'groups', 'rola': 'groups',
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


def _find(chip, email):
    """Istniejące konto dla wiersza: po numerze chip, a gdy go nie ma – po e-mailu."""
    p = UserProfile.objects.select_related('user').filter(chip_number=chip).first()
    if p:
        return p.user
    if email:
        found = list(User.objects.filter(email__iexact=email)[:2])
        if len(found) == 1:
            return found[0]
    return None


def _import(rows):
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
    if 'chip' not in cols:
        raise ValueError('W pierwszym wierszu brakuje kolumny „Chip”. Pobierz szablon i użyj jego nagłówków.')

    groups = _group_lookup()
    results, seen = [], set()

    def get(row, field):
        i = cols.get(field)
        return _text(row[i]) if i is not None and i < len(row) else ''

    for n, row in enumerate(rows, start=2):
        if n > MAX_ROWS:
            results.append({'n': n, 'kto': '', 'chip': '', 'status': 'error', 'opis': f'Przerwano – plik ma więcej niż {MAX_ROWS} wierszy.'})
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
        res = {'n': n, 'kto': f'{first} {last}'.strip() or email, 'chip': chip}
        results.append(res)

        problems = []
        if not chip:
            problems.append('brak numeru chip')
        elif len(chip) > 20:
            problems.append('numer chip dłuższy niż 20 znaków')
        if len(first) > 150 or len(last) > 150:
            problems.append('imię lub nazwisko za długie')
        if email:
            try:
                validate_email(email)
            except ValidationError:
                problems.append(f'niepoprawny e-mail „{email}”')
        row_groups = []
        for name in re.split(r'[;,\n]+', get(row, 'groups')):
            if not name.strip():
                continue
            g = groups.get(_norm(name))
            if g is None:
                problems.append(f'nieznana grupa „{name.strip()}”')
            elif g not in row_groups:
                row_groups.append(g)
        user = None if problems else _find(chip, email)
        if user is not None and user.pk in seen:
            problems.append('ta osoba występuje w pliku więcej niż raz')
        if problems:
            res.update(status='error', opis='; '.join(problems))
            continue

        with transaction.atomic():
            if user is None:
                user = create_chip_user(chip, first, last, email)
                user.groups.set(row_groups)
                res.update(status='added', opis=', '.join(g.name for g in row_groups) or 'brak grup')
            else:
                changes = []
                for attr, value, name in (('first_name', first, 'imię'), ('last_name', last, 'nazwisko'), ('email', email, 'e-mail')):
                    if value and getattr(user, attr) != value:
                        setattr(user, attr, value)
                        changes.append(name)
                if changes:
                    user.save()
                profile, _ = UserProfile.objects.get_or_create(user=user)
                if profile.chip_number != chip:  # konto znalezione po e-mailu
                    profile.chip_number = chip
                    profile.save()
                    changes.append('numer chip')
                if row_groups and set(user.groups.all()) != set(row_groups):
                    user.groups.set(row_groups)
                    changes.append('grupy')
                if changes:
                    res.update(status='updated', opis='zmieniono: ' + ', '.join(changes))
                else:
                    res.update(status='same', opis='bez zmian')
        seen.add(user.pk)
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
                results = _import(wb.worksheets[0].iter_rows(values_only=True))
                order = {'error': 0, 'added': 1, 'updated': 2, 'same': 3}
                ctx.update(
                    wynik=True,
                    results=sorted(results, key=lambda r: (order[r['status']], r['n'])),
                    licz={k: sum(1 for r in results if r['status'] == k) for k in order},
                )
            except ValueError as e:
                messages.error(request, str(e))
            except Exception:
                messages.error(request, 'Nie udało się odczytać pliku. Upewnij się, że to poprawny plik .xlsx.')
    return render(request, 'core/user_import.html', ctx)


@login_required
@user_passes_test(is_admin)
def user_import_template(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Użytkownicy'
    ws.append(['Imię', 'Nazwisko', 'E-mail', 'Chip', 'Grupy'])
    ws.append(['Jan', 'Przykładowy', 'jan.przykladowy@example.com', '12345', 'Kotłownia - Elektrycy; Engineering'])
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, width in zip('ABCDE', (18, 24, 34, 14, 48)):
        ws.column_dimensions[col].width = width
    for r in range(2, 502):  # chip jako tekst – zachowuje zera wiodące
        ws.cell(row=r, column=4).number_format = '@'
    info = wb.create_sheet('Instrukcja')
    for line in (
        'Wypełnij arkusz „Użytkownicy” – jeden wiersz to jedna osoba. Wiersz przykładowy usuń.',
        'Chip jest wymagany – służy do logowania. E-mail, imię i nazwisko są opcjonalne.',
        'Grupy oddziel średnikiem lub przecinkiem. Puste pole = grupy bez zmian (nowa osoba: brak grup).',
        'Osoby już istniejące są aktualizowane, nie dublowane. Konto jest rozpoznawane po numerze chip, a gdy go nie ma – po e-mailu.',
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
