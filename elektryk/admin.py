from django.contrib import admin
from .models import KontrolaElektryka, ElektrykUstawienia, RuchMagazynowy


@admin.register(KontrolaElektryka)
class KontrolaElektrykaAdmin(admin.ModelAdmin):
    list_display = ['start', 'elektryk', 'sol_stan_po', 'p138_stan_po', 'd280_stan_po', 'czystosc']
    date_hierarchy = 'start'


@admin.register(RuchMagazynowy)
class RuchMagazynowyAdmin(admin.ModelAdmin):
    list_display = ['data', 'produkt', 'typ', 'ilosc', 'autor']
    list_filter = ['produkt', 'typ']


@admin.register(ElektrykUstawienia)
class ElektrykUstawieniaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not ElektrykUstawienia.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
