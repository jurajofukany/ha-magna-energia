<p align="center"><img src="custom_components/magna/brand/icon.png" width="110" alt="Magna Energia iPortal"></p>
<h1 align="center">Magna Energia iPortal pre Home Assistant</h1>
<p align="center"><b>Slovensky</b> · <a href="README.en.md">English</a></p>
<p align="center">
  <a href="https://github.com/jurajofukany/ha-magna-energia/releases"><img src="https://img.shields.io/github/v/release/jurajofukany/ha-magna-energia" alt="Verzia"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.12%2B-41BDF5" alt="Home Assistant 2025.12+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-green" alt="Licencia MIT"></a>
</p>

Integrácia prenesie do Home Assistantu spotrebu, prebytky výroby a náklady zo zákazníckeho
portálu [Magna Energia iPortal](https://iportal.magna-energia.sk/), rozdelené do štyroch pásiem
tarify **4T Univerzál**. Stačí jej login a heslo do portálu.

> Neoficiálny projekt, so spoločnosťou MAGNA ENERGIA nie je nijako prepojený.
> Všetky údaje na obrázkoch sú vymyslené.

![Dashboard](docs/images/dashboard-sk.png)

## Čo dostaneš

- **Spotrebu, prebytok výroby a požičovňu** za posledný zúčtovaný deň, tento a minulý mesiac
- **Rozdelenie do pásiem** Noc, Ráno / Večer, Dopoludnie a Popoludnie
- **Náklady**: silová elektrina, distribúcia, fixné poplatky aj celkovú sumu
- **Najvyšší výkon** v mesiaci a kedy nastal
- **Históriu po dňoch a mesiacoch** v dlhodobých štatistikách, vhodnú aj pre panel Energia
- **Hotový dashboard** len z natívnych kariet
- Slovenčinu aj angličtinu podľa jazyka Home Assistantu

## Pre koho to je

Integrácia vznikla pre jeden konkrétny typ konta. Pred inštaláciou si over, či sedí s tvojím:

| Predpoklad | Ak to u teba neplatí |
|---|---|
| Tarifa **4T Univerzál** | Portál sa vždy pýta na 4T, pri inej tarife údaje nemusia sedieť. |
| Tri odberné miesta v portáli v poradí: spotreba, požičovňa, výroba | Uprav `eic_index` v `DELIVERY_POINTS` v [`const.py`](custom_components/magna/const.py). |
| Istič 25 A a výkon FVE 10 kWp (kvôli fixným poplatkom) | Uprav [sadzby](#sadzby-a-náklady). |

## Inštalácia

### Cez Marketplace alebo HACS

Novšie verzie Home Assistantu majú vstavaný **Marketplace**, v starších tú istú úlohu plní
[HACS](https://hacs.xyz/). Na vlastné repozitáre potrebujú obe prepojenie s kontom GitHub.

1. Otvor Marketplace (alebo HACS) a v ponuke zvoľ **Vlastné repozitáre**.
2. Vlož `https://github.com/jurajofukany/ha-magna-energia` a ako typ vyber **Integrácia**.
3. Vyhľadaj **Magna Energia iPortal** a nainštaluj ju.
4. **Reštartuj Home Assistant.**

### Ručne

1. Z [posledného vydania](https://github.com/jurajofukany/ha-magna-energia/releases/latest)
   skopíruj priečinok `custom_components/magna` do `/config/custom_components/magna`.
2. **Reštartuj Home Assistant.**

## Prvé nastavenie

### 1. Over si prihlásenie

Prihlás sa v prehliadači na [iportal.magna-energia.sk](https://iportal.magna-energia.sk/).
Rovnaký login a heslo použiješ v Home Assistante. Login je zvyčajne číslo zákazníka.

### 2. Pridaj integráciu

**Nastavenia → Zariadenia a služby → Pridať integráciu → Magna Energia iPortal**

Vyplň login a heslo a daj **Odoslať**. Údaje sa hneď overia na portáli.

<img src="docs/images/setup-login-sk.png" width="600" alt="Prihlásenie do portálu">

### 3. Potvrď zariadenia

Vzniknú tri zariadenia: Spotreba, Prebytok výroby a Požičovňa. Oblasť priraďovať nemusíš,
stačí **Preskočiť a dokončiť**.

<img src="docs/images/setup-done-sk.png" width="600" alt="Vytvorené zariadenia">

Senzory majú hodnoty hneď. Do štatistík sa zapíše tento a minulý mesiac, v grafoch sa objavia
do niekoľkých minút. Staršie mesiace integrácia nesťahuje, história pribúda odo dňa inštalácie.

<img src="docs/images/integration-sk.png" width="600" alt="Prehľad integrácie">

### 4. Pridaj dashboard

1. **Nastavenia → Dashboardy → Pridať dashboard → Nový dashboard od začiatku**.
2. Otvor ho, klikni na **ceruzku → ⋮ → Raw configuration editor**.
3. Nahraď celý obsah súborom [`lovelace_magna_energia.yaml`](lovelace_magna_energia.yaml) a ulož.

Súbor sedí s čistou inštaláciou v slovenskom Home Assistante. Pre anglický je
[`lovelace_magna_energia_en.yaml`](lovelace_magna_energia_en.yaml). Ak karta hlási, že entita
neexistuje, porovnaj jej ID v **Vývojárske nástroje → Stavy**. Inštalácie staršie než v0.4.0
majú pri denných senzoroch príponu `_den` namiesto `_posledny_den`.

<img src="docs/images/charts-sk.png" width="400" alt="Grafy po dňoch a mesiacoch">

### 5. Nastav interval (nepovinné)

Na stránke integrácie klikni na **ozubené koleso**. Predvolených 12 hodín stačí, portál dopĺňa
údaje raz denne.

<img src="docs/images/options-sk.png" width="600" alt="Interval sťahovania">

### 6. Pridaj do panela Energia (nepovinné)

V nastavení panela Energia vyber ako odber zo siete `magna:spotreba_total` a ako dodávku do
siete `magna:vyroba_total`. Ak už panel meria menič alebo elektromer, nepridávaj oboje, spotreba
by sa zdvojila.

## Prečo nevidím dnešnú spotrebu

iPortal je fakturačný portál, nie živé meranie. Deň sa v ňom objaví až po zúčtovaní, zvyčajne
nasledujúci deň, niekedy neskôr. Senzory **(posledný deň)** preto ukazujú posledný zúčtovaný deň
a jeho dátum je v senzore **Posledný zúčtovaný deň**.

Požičovňa väčšinou ukazuje 0, vrátená elektrina sa napočíta až pri fakturácii.

## Senzory

| Senzor | Spotreba | Prebytok výroby | Požičovňa |
|---|:-:|:-:|:-:|
| Spolu: posledný deň, mesiac, minulý mesiac | ✅ | ✅ | ✅ |
| Štyri pásma: posledný deň, mesiac | ✅ | ✅ | – |
| Posledný zúčtovaný deň | ✅ | ✅ | ✅ |
| Maximálny výkon a jeho čas | ✅ | ✅ | – |
| Náklady: mesiac, minulý mesiac | ✅ | – | – |

**Pásma:** Noc 22–06, Ráno / Večer 06–09 a 19–22, Dopoludnie 09–13, Popoludnie 13–19.

### Sadzby a náklady

Portál uvádza len cenu silovej elektriny bez DPH. Zvyšok integrácia dopočíta:

| Senzor | Výpočet | DPH |
|---|---|---|
| Náklady podľa portálu | hodnota z portálu | bez |
| Distribúcia | kWh × sadzba | s |
| Náklady spolu s distribúciou | silová × 1,19 + distribúcia | s |
| Fixné poplatky | odberné miesto + istič + odchýlka, za celý mesiac | s |
| Odber celkom s fixnými poplatkami | súčet všetkého | s |

Sadzby sú v [`const.py`](custom_components/magna/const.py) (`DISTRIBUTION_PRICE_EUR_KWH_NO_VAT`,
`FIXED_FEE_*`, `ELECTRICITY_VAT_RATE`). Pochádzajú z faktúr z roku 2026, porovnaj ich so svojou.
Aktualizácia integrácie úpravu v súbore prepíše. Výsledok je odhad, záväzná je len faktúra.

### Dlhodobé štatistiky

| Štatistika | Obsah |
|---|---|
| `magna:spotreba_total` | odber zo siete po dňoch |
| `magna:vyroba_total` | prebytok výroby po dňoch |
| `magna:pozicovna_total` | vrátená elektrina po dňoch |
| `magna:spotreba_*`, `magna:vyroba_*` | pásma `noc`, `rano_vecer`, `dopoludnie`, `popoludnie` |

Pri každom stiahnutí sa porovná tento a minulý mesiac, neskoro zúčtované dni sa tak opravia samy.

## Riešenie problémov

| Problém | Čo s tým |
|---|---|
| **Nesprávny login alebo heslo** | Skús tie isté údaje priamo na portáli. |
| Home Assistant žiada nové heslo | Stane sa po troch odmietnutiach za sebou. Zadaj aktuálne heslo. |
| Senzory sú nedostupné | Portál zrejme nefunguje, integrácia to skúsi znova sama. |
| Posledný deň sa nemení | Portál ešte nezúčtoval ďalší deň. |
| Grafy sú prázdne | Počkaj pár minút po inštalácii a obnov stránku. |
| Ukazuje sa stará hodnota v grafe | Obnov stránku cez Ctrl+F5, aplikáciu zavri a otvor. |

Ak to nepomôže, [nahlás problém](https://github.com/jurajofukany/ha-magna-energia/issues)
a prilož log. Pozor: názov záznamu integrácie obsahuje tvoj login, na snímkach obrazovky ho zakry.

## Súkromie a bezpečnosť

- Integrácia komunikuje len s `iportal.magna-energia.sk`, údaje nikam inam neposiela.
- Heslo sa nezapisuje do logu a v diagnostike je skryté.
- Home Assistant ukladá heslo **nešifrovane** v `/config/.storage/core.config_entries`. Prečíta ho
  každý, kto má prístup k `/config` alebo k nešifrovanej zálohe.
- Diagnostika obsahuje tvoju spotrebu a náklady, pred zverejnením ju skontroluj.

## Vývoj

```bash
pip install -r requirements_test.txt
pytest
```

Testy bežia v skutočnom Home Assistante proti falošnému portálu, prihlasovacie údaje netreba.

## Licencia

[MIT](LICENSE)
