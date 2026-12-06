# Recorded Open-Meteo answers for the weather of a PAST day

Three real bodies, kept as files because the shape of a provider's answer is a
fact about the provider and not about our test — a hand-written dict agrees with
whoever wrote it last, which is the lesson `test_wire_field_names.py` exists for.

Every one of them was recorded on **2026-09-09** against the real service, and
**none of them spent the commercial key**: two came from the free forecast host,
which is the one use `geo.py` still allows it (a laptop taking a measurement),
and the refusal came from the customer host with no key at all.

They were first recorded the same day against the **Historical Weather API**
(`archive-api.open-meteo.com/v1/archive`), which is why the directory is named
`open_meteo_archive`; they were re-recorded a few hours later against the
**forecast endpoint**, once it was measured that the endpoint the Standard plan
carries answers past dates itself (`routes/flight_context.py::OPEN_METEO_PAST_URL`
has the table). The directory name stayed: `tenancy.WEATHER_ARCHIVE` kept its
name for the same reason, a history that renames itself has to be reinterpreted.

| File | HTTP | Recorded with |
|---|---|---|
| `available.json` | 200 | `GET api.open-meteo.com/v1/forecast` · 43.4623 / -3.8100 · `start_date=end_date=2026-08-01` (39 days back) · the nine `ARCHIVE_HOURLY` variables · `wind_speed_unit=ms` · `timezone=UTC` |
| `not_on_the_plan.json` | 401 | `GET customer-api.open-meteo.com/v1/forecast` with **no** `apikey` |
| `no_data.json` | 400 | the same call as the first, for **2026-05-01** (131 days back) — older than the window the endpoint keeps |

## What was changed, and it is only anonymisation

`available.json` is the body byte for byte except for one edit, in the header
and not in the figures: `generationtime_ms` **dropped**, because it is how long
that one call took on their machine, so it would be the only field in the file
that cannot be reproduced. `latitude` / `longitude` are left as the provider
**echoed** them (43.46 / -3.8100004, the model cell), not as they were asked.

## The two things these fixtures prove that a dict could not

**The window has an edge and it is closer than the documented one.** `past_days`
is documented 0–92 and the 400 names a range of 93 days back; measured the same
day, 64 days back answers 24 of 24 hours and **66 days back answers 200 with the
slot present and every column null** — the shape `Providers(archive_hour_is_empty=True)`
drives, so a day the window has let go of is never served as eight dashes.

**The refusal body has the shape Open-Meteo gives every failure**
(`{"error": true, "reason": …}`), and 401 is the status the customer host really
answers with no key. The other two codes in `_PROVIDER_REFUSES` (402, 403) are
driven from the test with this same body — the closest real thing there is,
rather than one invented to look plausible.
