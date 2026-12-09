from django.contrib.auth.models import User
from django.db import models

# Progi zamówienia: stan magazynowy poniżej progu oznacza „niski stan”.
LIMITS = {'sol': 25, 'p138': 60, 'd280': 60}
NAMES = {
    'sol':  {'prod': 'Sól zmiękczająca', 'unit': 'worków'},
    'p138': {'prod': 'Eurocept P138S',   'unit': 'l'},
    'd280': {'prod': 'Eurocept D280',    'unit': 'l'},
}
# produkt -> pole zużycia, pole stanu po wpisie, dawne pole „stan na magazynie” (wpisy sprzed zmiany)
PROD = {
    'sol':  {'use': 'sol_wsyp', 'stan': 'sol_stan_po',  'legacy': 'sol_mag',  'verb': 'Wsypano'},
    'p138': {'use': 'p138_dol', 'stan': 'p138_stan_po', 'legacy': 'p138_mag', 'verb': 'Dolano'},
    'd280': {'use': 'd280_dol', 'stan': 'd280_stan_po', 'legacy': 'd280_mag', 'verb': 'Dolano'},
}
REASONS = ['Odsalanie', 'Kondensat', 'Inna']
NASTAWY = [
    ('pompa1', 'Pompa 1'), ('pompa2', 'Pompa 2'), ('pompa3', 'Pompa 3'),
    ('pompa4', 'Pompa 4'), ('zawor1', 'Zawór 1'), ('zawor2', 'Zawór 2'),
]


class KontrolaElektryka(models.Model):
    elektryk = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='kontrole_elektryka', verbose_name='Elektryk')
    start = models.DateTimeField(verbose_name='Rozpoczęto wpisywanie')
    zapisano = models.DateTimeField(auto_now_add=True, verbose_name='Zapisano')

    sol_duzy = models.FloatField(verbose_name='Sól – zbiornik duży [%]')
    sol_maly = models.FloatField(verbose_name='Sól – zbiornik mały [%]')
    sol_wsyp = models.FloatField(null=True, blank=True, verbose_name='Sól – wsypano [worki]')
    sol_stan_po = models.FloatField(null=True, blank=True, verbose_name='Sól – stan magazynu po [worki]')
    p138_zb = models.FloatField(verbose_name='Eurocept P138S – zbiornik [%]')
    p138_dol = models.FloatField(null=True, blank=True, verbose_name='Eurocept P138S – dolano [l]')
    p138_stan_po = models.FloatField(null=True, blank=True, verbose_name='Eurocept P138S – stan magazynu po [l]')
    d280_zb = models.FloatField(verbose_name='Eurocept D280 – zbiornik [%]')
    d280_dol = models.FloatField(null=True, blank=True, verbose_name='Eurocept D280 – dolano [l]')
    d280_stan_po = models.FloatField(null=True, blank=True, verbose_name='Eurocept D280 – stan magazynu po [l]')
    # wpisy sprzed wprowadzenia magazynu: stan wpisywany ręcznie
    sol_mag = models.FloatField(null=True, blank=True, verbose_name='Sól – magazyn [worki] (dawny wpis)')
    p138_mag = models.FloatField(null=True, blank=True, verbose_name='Eurocept P138S – magazyn [l] (dawny wpis)')
    d280_mag = models.FloatField(null=True, blank=True, verbose_name='Eurocept D280 – magazyn [l] (dawny wpis)')

    zrzut = models.CharField(max_length=20, verbose_name='Zrzut wody do kanału – przyczyna')
    zrzut_inna = models.CharField(max_length=200, blank=True, verbose_name='Inna przyczyna zrzutu')

    pompa1_n = models.CharField(max_length=30, verbose_name='Pompa 1 – nastawa')
    pompa2_n = models.CharField(max_length=30, verbose_name='Pompa 2 – nastawa')
    pompa3_n = models.CharField(max_length=30, verbose_name='Pompa 3 – nastawa')
    pompa4_n = models.CharField(max_length=30, verbose_name='Pompa 4 – nastawa')
    zawor1_n = models.CharField(max_length=30, verbose_name='Zawór 1 – nastawa')
    zawor2_n = models.CharField(max_length=30, verbose_name='Zawór 2 – nastawa')

    cisnienie = models.FloatField(verbose_name='Ciśnienie wody miejskiej [bar]')
    licznik_schl = models.FloatField(verbose_name='Stan licznika wody schładzacza')
    licznik_zm = models.FloatField(verbose_name='Stan licznika stacji zmiękczania wody')
    kolumna = models.CharField(max_length=1, verbose_name='Nr pracującej kolumny')
    czystosc = models.CharField(max_length=3, verbose_name='Czystość pomieszczenia')
    uwagi = models.CharField(max_length=500, blank=True, verbose_name='Uwagi')

    class Meta:
        verbose_name = 'Kontrola dzienna elektryka'
        verbose_name_plural = 'Kontrole dzienne elektryka'
        ordering = ['-start']

    def __str__(self):
        return f'Kontrola elektryka {self.start:%Y-%m-%d %H:%M}'

    def stan(self, p):
        """Stan magazynu zapisany przy wpisie (dla dawnych wpisów: wartość wpisana ręcznie)."""
        v = getattr(self, PROD[p]['stan'])
        return v if v is not None else getattr(self, PROD[p]['legacy'])

    def niski_stan(self):
        return [p for p, limit in LIMITS.items() if self.stan(p) is not None and self.stan(p) < limit]

    def as_dict(self):
        d = {'start': self.start.isoformat()}
        for f in ('sol_duzy', 'sol_maly', 'sol_wsyp', 'sol_stan_po', 'p138_zb', 'p138_dol', 'p138_stan_po',
                  'd280_zb', 'd280_dol', 'd280_stan_po', 'sol_mag', 'p138_mag', 'd280_mag',
                  'zrzut', 'zrzut_inna', 'pompa1_n', 'pompa2_n', 'pompa3_n', 'pompa4_n', 'zawor1_n', 'zawor2_n',
                  'cisnienie', 'licznik_schl', 'licznik_zm', 'kolumna', 'czystosc', 'uwagi'):
            v = getattr(self, f)
            if v is not None:
                d[f] = v
        d['niski_stan'] = self.niski_stan()
        return d


class RuchMagazynowy(models.Model):
    """Dostawa (zwiększa stan) albo inwentaryzacja (ustawia stan od nowa)."""
    DOSTAWA, INWENTARYZACJA = 'dostawa', 'inwentaryzacja'
    TYPY = [(DOSTAWA, 'Dostawa'), (INWENTARYZACJA, 'Inwentaryzacja')]

    data = models.DateTimeField(verbose_name='Data i godzina')
    produkt = models.CharField(max_length=10, choices=[(p, n['prod']) for p, n in NAMES.items()], verbose_name='Produkt')
    typ = models.CharField(max_length=20, choices=TYPY, verbose_name='Rodzaj')
    ilosc = models.FloatField(verbose_name='Ilość')
    autor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+', verbose_name='Wpisał(a)')
    zapisano = models.DateTimeField(auto_now_add=True, verbose_name='Zapisano')

    class Meta:
        verbose_name = 'Ruch magazynowy'
        verbose_name_plural = 'Ruchy magazynowe'
        ordering = ['-data']

    def __str__(self):
        return f'{self.get_typ_display()} {self.get_produkt_display()} {self.ilosc:g} ({self.data:%Y-%m-%d})'

    def as_dict(self):
        return {'data': self.data.isoformat(), 'produkt': self.produkt, 'typ': self.typ, 'ilosc': self.ilosc}


def stan_magazynu():
    """Bieżący stan każdego produktu: dostawy i inwentaryzacje minus zużycie z formularzy.
    Zwraca {produkt: stan albo None, gdy nie ma żadnych danych}."""
    out = {}
    for p, meta in PROD.items():
        ev = [(r.data, 0, r.typ, r.ilosc) for r in RuchMagazynowy.objects.filter(produkt=p)]
        ev += [(start, 1, 'use', n) for start, n in
               KontrolaElektryka.objects.exclude(**{meta['use']: None}).values_list('start', meta['use'])]
        ev.sort(key=lambda e: (e[0], e[1]))
        s = None
        for _, _, kind, n in ev:
            if kind == RuchMagazynowy.INWENTARYZACJA:
                s = n
            elif kind == RuchMagazynowy.DOSTAWA:
                s = (s or 0) + n
            else:
                s = (s or 0) - n
        out[p] = round(s, 3) if s is not None else None
    return out


class ElektrykUstawienia(models.Model):
    odbiorcy = models.JSONField(default=list, blank=True, verbose_name='Odbiorcy e-mail')

    class Meta:
        verbose_name = 'Ustawienia kontroli elektryka'
        verbose_name_plural = 'Ustawienia kontroli elektryka'

    def __str__(self):
        return 'Ustawienia kontroli elektryka'

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
