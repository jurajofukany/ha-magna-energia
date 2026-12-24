<p align="center"><img src="custom_components/magna/brand/icon.png" width="110" alt="Magna Energia iPortal"></p>
<h1 align="center">Magna Energia iPortal for Home Assistant</h1>
<p align="center"><a href="README.md">Slovensky</a> · <b>English</b></p>
<p align="center">
  <a href="https://github.com/jurajofukany/ha-magna-energia/releases"><img src="https://img.shields.io/github/v/release/jurajofukany/ha-magna-energia" alt="Release"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.12%2B-41BDF5" alt="Home Assistant 2025.12+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
</p>

This integration brings your consumption, surplus production and costs from the Slovak customer
portal [Magna Energia iPortal](https://iportal.magna-energia.sk/) into Home Assistant, split into
the four bands of the **4T Univerzál** tariff. All it needs is your portal login and password.

> Unofficial project, not affiliated with MAGNA ENERGIA.
> All data in the screenshots is made up.

![Dashboard](docs/images/dashboard-en.png)

## What you get

- **Consumption, surplus production and energy lending** for the last settled day, this month and
  the previous month
- **A split into bands**: Night, Morning / Evening, Late morning and Afternoon
- **Costs**: energy, distribution, fixed fees and the grand total
- **Peak power** of the month and when it occurred
- **Daily and monthly history** in long-term statistics, also usable in the Energy dashboard
- **A ready-made dashboard** built from native cards only
- Slovak and English, following your Home Assistant language

## Who it is for

The integration was built for one particular type of account. Check that yours matches:

| Assumption | If yours differs |
|---|---|
| **4T Univerzál** tariff | The portal is always queried for 4T; data may be wrong on another tariff. |
| Three delivery points in this order: consumption, energy lending, production | Edit `eic_index` in `DELIVERY_POINTS` in [`const.py`](custom_components/magna/const.py). |
| 25 A main breaker and 10 kWp of solar (for the fixed fees) | Edit the [rates](#rates-and-costs). |

## Installation

### Marketplace or HACS

Recent Home Assistant versions include the **Marketplace**; on older ones use
[HACS](https://hacs.xyz/). Both need a connected GitHub account for custom repositories.

1. Open the Marketplace (or HACS) and choose **Custom repositories** from the menu.
2. Enter `https://github.com/jurajofukany/ha-magna-energia` and select the type **Integration**.
3. Find **Magna Energia iPortal** and install it.
4. **Restart Home Assistant.**

### Manual

1. Copy `custom_components/magna` from the
   [latest release](https://github.com/jurajofukany/ha-magna-energia/releases/latest) to
   `/config/custom_components/magna`.
2. **Restart Home Assistant.**

## First-time setup

### 1. Check your login

Sign in at [iportal.magna-energia.sk](https://iportal.magna-energia.sk/) in a browser. Home
Assistant uses the same login and password. The login is usually your customer number.

### 2. Add the integration

**Settings → Devices & services → Add integration → Magna Energia iPortal**

Fill in the login and password and choose **Submit**. They are verified against the portal
right away.

<img src="docs/images/setup-login-en.png" width="600" alt="Portal login">

### 3. Confirm the devices

Three devices are created: Consumption, Surplus production and Energy lending. Assigning an area
is optional; **Skip and finish** is enough.

<img src="docs/images/setup-done-en.png" width="600" alt="Created devices">

Sensors have values immediately. This month and the previous one are written to statistics and
appear in the charts within a few minutes. Older months are not downloaded; history grows from
the day you install.

<img src="docs/images/integration-en.png" width="600" alt="Integration overview">

### 4. Add the dashboard

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch**.
2. Open it and choose **pencil → ⋮ → Raw configuration editor**.
3. Replace everything with [`lovelace_magna_energia_en.yaml`](lovelace_magna_energia_en.yaml)
   and save.

The file matches a fresh installation with Home Assistant set to English. For Slovak use
[`lovelace_magna_energia.yaml`](lovelace_magna_energia.yaml). If a card reports a missing entity,
compare its ID in **Developer tools → States**.

<img src="docs/images/charts-en.png" width="400" alt="Daily and monthly charts">

### 5. Set the interval (optional)

Click the **gear** on the integration page. The default of 12 hours is enough, as the portal adds
data once a day.

<img src="docs/images/options-en.png" width="600" alt="Polling interval">

### 6. Add it to the Energy dashboard (optional)

In the Energy dashboard settings, choose `magna:spotreba_total` as grid consumption and
`magna:vyroba_total` as return to grid. If an inverter or meter already provides these, do not add
both, or your consumption will be counted twice.

## Why today's consumption is missing

iPortal is a billing portal, not live metering. A day appears only after it is settled, usually
the next day and sometimes later. The **(last settled day)** sensors therefore show the most
recent settled day, and its date is in the **Last settled day** sensor.

Energy lending is usually 0, because returned electricity is only counted at invoicing.

## Sensors

| Sensor | Consumption | Surplus production | Energy lending |
|---|:-:|:-:|:-:|
| Total: last settled day, month, previous month | ✅ | ✅ | ✅ |
| Four bands: last settled day, month | ✅ | ✅ | – |
| Last settled day | ✅ | ✅ | ✅ |
| Peak power and its time | ✅ | ✅ | – |
| Costs: month, previous month | ✅ | – | – |

**Bands:** Night 22–06, Morning / Evening 06–09 and 19–22, Late morning 09–13, Afternoon 13–19.

### Rates and costs

The portal only reports the energy price without VAT. The integration calculates the rest:

| Sensor | Calculation | VAT |
|---|---|---|
| Portal cost | value from the portal | excl. |
| Distribution | kWh × rate | incl. |
| Cost including distribution | energy × 1.19 + distribution | incl. |
| Fixed fees | delivery point + breaker + imbalance, for the whole month | incl. |
| Total cost including fixed fees | sum of everything | incl. |

The rates are in [`const.py`](custom_components/magna/const.py)
(`DISTRIBUTION_PRICE_EUR_KWH_NO_VAT`, `FIXED_FEE_*`, `ELECTRICITY_VAT_RATE`). They come from 2026
invoices, so compare them with yours. Updating the integration overwrites edits to this file. The
result is an estimate; only the invoice is binding.

### Long-term statistics

| Statistic | Content |
|---|---|
| `magna:spotreba_total` | grid import by day |
| `magna:vyroba_total` | surplus production by day |
| `magna:pozicovna_total` | returned electricity by day |
| `magna:spotreba_*`, `magna:vyroba_*` | bands `noc` (night), `rano_vecer` (morning/evening), `dopoludnie` (late morning), `popoludnie` (afternoon) |

Every refresh compares this month and the previous one, so days settled late correct themselves.

## Troubleshooting

| Problem | What to do |
|---|---|
| **Invalid login or password** | Try the same credentials directly on the portal. |
| Home Assistant asks for a new password | This happens after three rejected logins in a row. Enter the current password. |
| Sensors are unavailable | The portal is probably down; the integration retries on its own. |
| The last settled day does not change | The portal has not settled another day yet. |
| Charts are empty | Wait a few minutes after installation and reload the page. |
| A chart shows an old value | Reload with Ctrl+F5, or close and reopen the app. |

If that does not help, [open an issue](https://github.com/jurajofukany/ha-magna-energia/issues)
and attach the log. Note that the integration entry's name contains your login, so hide it in
screenshots.

## Privacy and security

- The integration only talks to `iportal.magna-energia.sk` and sends your data nowhere else.
- The password is never logged and is redacted in diagnostics.
- Home Assistant stores the password **unencrypted** in `/config/.storage/core.config_entries`.
  Anyone with access to `/config` or an unencrypted backup can read it.
- Diagnostics contain your consumption and costs; review them before sharing.

## Development

```bash
pip install -r requirements_test.txt
pytest
```

The tests run in a real Home Assistant against a fake portal, so no credentials are needed.

## License

[MIT](LICENSE)
