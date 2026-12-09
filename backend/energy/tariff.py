"""Tarif de l'énergie et plafonds d'une transaction (une seule source pour tout le backend).

Tarif pratiqué à Goma et à Rutshuru : 40 kWh pour 10 US$ ou 25 000 FC, soit
625 FC (0,25 US$) le kWh, au taux de change de 1 US$ = 2 500 FC.
"""
from decimal import Decimal

CDF_PER_KWH = Decimal("625")             # tarif : prix de 1 kWh en francs congolais (FC)
CDF_PER_USD = Decimal("2500")            # taux de change : 1 US$ = 2 500 FC
USD_PER_KWH = CDF_PER_KWH / CDF_PER_USD  # tarif en US$, cohérent avec le taux (0,25 US$ le kWh)

# Plafond d'une transaction (vente revendeur, paiement en ligne, token) : 2 000 kWh, car chaque
# recharge a aussi un code de secours à 20 chiffres, qui porte au plus 2 097 kWh
# (keypad_token.MAX_ENERGY_WH). Au tarif ci-dessus : 1 250 000 FC ou 500 US$.
MAX_TOKEN_KWH = Decimal("2000")
MAX_AMOUNT_CDF = MAX_TOKEN_KWH * CDF_PER_KWH
MAX_AMOUNT_USD = MAX_AMOUNT_CDF / CDF_PER_USD
