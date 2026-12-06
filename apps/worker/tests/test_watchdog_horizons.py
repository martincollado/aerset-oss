# SPDX-License-Identifier: AGPL-3.0-or-later
"""the silence horizon follows the schedule, in both directions -------------

2026-09-15, pro: «spot_suggestions lleva más de 26 h sin terminar bien» and the
same for `training_currency` — two WEEKLY jobs that had finished fine on Monday
and were being measured against the DAILY horizon. `SILENCE_HOURS` carried its
own warning («if you add a weekly one, add it here») and nobody did. A sentence
is not a guard; this is. It reads `main.py` as text, because the schedule is a
literal `CronTrigger(day_of_week=...)` next to an `id="..."`, and crosses it
with the table: every weekly job must have a horizon of at least a week, and
every horizon of at least a week must belong to a weekly job — so the exception
cannot outlive the schedule that justified it.
"""

import re
from pathlib import Path

from aerset_worker.jobs import watchdog as wd

_MAIN = Path(__file__).resolve().parents[1] / "src" / "aerset_worker" / "main.py"
_WEEKLY = re.compile(r'CronTrigger\(\s*day_of_week="[a-z,]+".*?\bid="([a-z_]+)"', re.S)


def _weekly_job_ids() -> set[str]:
    return set(_WEEKLY.findall(_MAIN.read_text()))


def test_the_schedule_has_weekly_jobs_so_this_guard_is_not_vacuous():
    assert _weekly_job_ids() >= {"training_currency", "spot_suggestions"}


def test_every_weekly_job_gets_a_weekly_silence_horizon():
    week = 7 * 24
    for job_id in _weekly_job_ids():
        assert wd._silence_hours(job_id) >= week, (
            f"{job_id} runs weekly but the watchdog waits only "
            f"{wd._silence_hours(job_id)} h for an ok: that is a false alert "
            "every Tuesday. Add it to SILENCE_HOURS."
        )


def test_no_daily_job_is_forgiven_a_whole_week():
    weekly = _weekly_job_ids()
    for job_id, hours in wd.SILENCE_HOURS.items():
        if hours >= 7 * 24:
            assert job_id in weekly, (
                f"{job_id} is forgiven {hours} h of silence but main.py no longer "
                "schedules it weekly: the exception outlived its reason."
            )
