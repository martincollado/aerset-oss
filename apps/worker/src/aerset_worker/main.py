# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset worker: Asyncz scheduler + the read-only ops dashboard.

Same shape as portfolio-system's worker.

**The corpus ingestion is deliberately NOT one of these jobs** (issue #172). It
re-embeds, a full pass costs ~0,12 €, and the corpus changes when a person
changes it — a scheduled run would spend that on its own the day somebody edits
`extract.py`. It is launched by hand from the cluster; what is scheduled is
`corpus_health`, which makes the same comparison without writing and closes its
row as `error` when a run is due. See that module's header.

Singleton by deployment (replicas: 1, in-memory task store, no leader election).
"""

import asyncio
import contextlib
import secrets

import structlog
import uvicorn
from asyncz.contrib.dashboard.admin import AsynczAdmin, SimpleUsernamePasswordBackend
from asyncz.contrib.dashboard.admin.protocols import User
from asyncz.schedulers import AsyncIOScheduler
from asyncz.triggers import CronTrigger, IntervalTrigger

from aerset_domain.catalog_models3d import CATALOG_MODEL_SWEEP_S
from aerset_domain.catalog_models3d import NOTIFY_CHANNEL as CATALOG_MODEL_CHANNEL
from aerset_domain.djilog import QUEUE_SWEEP_S
from aerset_domain.error_reporting import init_error_reporting
from aerset_domain.observability import RequestLogMiddleware, setup_logging
from aerset_domain.preflight_video import CHANNEL as PREFLIGHT_VIDEO_CHANNEL
from aerset_domain.provider_usage import SNAPSHOT_INTERVAL_S
from aerset_worker.db import get_session_factory
from aerset_worker.doorbell import listen as listen_on
from aerset_worker.health import HEALTHZ_PATH, Healthz
from aerset_worker.jobs.aerodrome_frequencies import refresh_aerodrome_frequencies
from aerset_worker.jobs.agent_admin_sweep import sweep_agent_admin
from aerset_worker.jobs.ai_gateway import prune_ai_keys, reconcile_ai_spend
from aerset_worker.jobs.battery_health_sweep import check_battery_health
from aerset_worker.jobs.catalog_models import optimize_catalog_models
from aerset_worker.jobs.contact_sweep import sweep_contact
from aerset_worker.jobs.corpus_health import report_corpus_health
from aerset_worker.jobs.dji_import import import_dji_logs, listen_for_imports
from aerset_worker.jobs.document_expiry import check_document_expiry
from aerset_worker.jobs.enaire_services import watch_enaire_services
from aerset_worker.jobs.fleet_alerts import check_fleet_alerts
from aerset_worker.jobs.gnss_elements import refresh_gnss_elements
from aerset_worker.jobs.history_export import export_histories, listen_for_exports
from aerset_worker.jobs.history_export_sweep import sweep_history_exports
from aerset_worker.jobs.job_alert_sweep import check_job_alerts
from aerset_worker.jobs.job_board_sweep import sweep_job_board
from aerset_worker.jobs.map_budget import check_map_budget
from aerset_worker.jobs.margin_report import report_cost
from aerset_worker.jobs.notice_mail import NOTICE_MAIL_INTERVAL_S, mail_notices
from aerset_worker.jobs.notice_push import NOTICE_PUSH_INTERVAL_S, push_notices
from aerset_worker.jobs.notice_sweep import sweep_notices
from aerset_worker.jobs.preflight_video import read_preflight_videos, sweep_expired_videos
from aerset_worker.jobs.provider_usage import snapshot_provider_usage
from aerset_worker.jobs.rate_limit_sweep import sweep_rate_limit
from aerset_worker.jobs.service_health import check_services
from aerset_worker.jobs.spot_suggestions import check_spot_suggestions
from aerset_worker.jobs.storage_sweep import report_storage
from aerset_worker.jobs.token_sweep import sweep_extension_tokens
from aerset_worker.jobs.training_currency import check_training_currency
from aerset_worker.jobs.user_notice_sweep import sweep_user_notices
from aerset_worker.jobs.voice_clip_sweep import sweep_voice_clips
from aerset_worker.jobs.voice_note_sweep import sweep_voice_notes
from aerset_worker.jobs.waitlist_sweep import sweep_waitlist
from aerset_worker.jobs.watchdog import watch
from aerset_worker.jobs.webhook_delivery import deliver_webhooks, prune_webhook_deliveries
from aerset_worker.log_storage import FileLogStorage
from aerset_worker.recording import PROCESS_STARTED_AT, close_interrupted, heartbeat, recorded
from aerset_worker.settings import get_settings


async def main() -> None:
    settings = get_settings()

    # The setup no longer lives here. It was the only one of the three that
    # existed, and even so it only reached our own lines: Asyncz, uvicorn and
    # httpx2 write through the standard library's `logging`, which came out
    # untouched and looking different — two formats in the same stream. The one
    # in `observability` puts both pipes into one, so a uvicorn error now comes
    # out carrying the `request_id` of the request that caused it. And the hand
    # tuning of httpx2/httpcore2 is there, with the rest of the noisy libraries
    # (and of httpx/httpcore, which third-party SDKs still bring in).
    def _montar_logs() -> None:
        setup_logging(
            service="worker",
            environment=settings.environment,
            level=settings.log_level,
            fmt=settings.log_format,
        )

    _montar_logs()
    # Sentry, errors only, and only where the cluster sets SENTRY_DSN.
    init_error_reporting()

    log = structlog.get_logger(__name__)
    log.info("worker_starting", environment=settings.environment)

    session_factory = get_session_factory()
    scheduler = AsyncIOScheduler(timezone="Europe/Madrid")

    # Daily corpus health report. **It is no longer "non-critical"** (issue
    # #172): it used to count rows, and all its numbers were right while stg and
    # production served four months of text from an extractor this repository
    # removed for licensing. It now compares what is ingested against what
    # today's code would produce, and FAILS when they differ — which is the only
    # way the watchdog ever hears about it.
    scheduler.add_task(
        recorded(session_factory, "corpus_health", report_corpus_health),
        CronTrigger(hour=7, minute=0, timezone="Europe/Madrid"),
        id="corpus_health",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=600,
        coalesce=True,
    )

    # Document expiry, daily and early: a warning is only useful before the day
    # it matters. Idempotent by dedupe key, so a catch-up run is harmless.
    scheduler.add_task(
        recorded(session_factory, "document_expiry", check_document_expiry),
        CronTrigger(hour=6, minute=30, timezone="Europe/Madrid"),
        id="document_expiry",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Battery health, daily and right after the documents (#245, migration 0108).
    #
    # **Daily and not hourly, and the reason is what it reads**: the figures come
    # off CONFIRMED flights, so nothing can change between two runs unless somebody
    # imported and confirmed a record in between — and a pack that crossed a
    # threshold this morning is not more urgent at 14:00 than at 06:40. Hourly would
    # be twenty-four scans of every studio's logbook to find the same rows.
    #
    # Six-forty and not six-thirty: `document_expiry` is at 06:30 and both walk every
    # tenant setting `app.tenant_id`. Ten minutes apart rather than together because
    # the worker is limited to one core (`infra/kustomize/base/worker/deployment.yaml`),
    # and two per-tenant sweeps starting in the same second is the shape that makes a
    # slow morning look like an outage in `job_runs`.
    #
    # Idempotent by `dedupe_key` (battery + reason, no date), so a catch-up run after
    # a restart warns about nothing twice.
    scheduler.add_task(
        recorded(session_factory, "battery_health", check_battery_health),
        CronTrigger(hour=6, minute=40, timezone="Europe/Madrid"),
        id="battery_health",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Fleet alerts, daily and right behind the battery (#249, phase 7).
    #
    # **Six-fifty and not six-forty**, for the same reason `battery_health` is ten
    # minutes behind `document_expiry`: the worker is limited to one core
    # (`infra/kustomize/base/worker/deployment.yaml`) and these three all walk every
    # tenant setting `app.tenant_id`, so starting two per-tenant sweeps in the same
    # second is the shape that makes a slow morning look like an outage in
    # `job_runs`.
    #
    # **Daily and not weekly**, unlike the currency sweep below, and the difference
    # is what each one watches: a firmware split appears the moment a record is
    # imported and an operator can act on it before the next shoot, while a recency
    # figure moves on the scale of a season. Idempotent by `dedupe_key` (see the
    # job's `_KEYS`), so a catch-up run after a restart warns about nothing twice.
    scheduler.add_task(
        recorded(session_factory, "fleet_alerts", check_fleet_alerts),
        CronTrigger(hour=6, minute=50, timezone="Europe/Madrid"),
        id="fleet_alerts",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Pilot currency, WEEKLY, Mondays at 07:45 (#249, phase 7).
    #
    # **Weekly and not daily, and that is the decision rather than a saving.** What
    # it reads is minutes over a ninety-day window: between two mornings that figure
    # cannot move by more than one day's flying, so a daily pass would be seven
    # scans of every studio's logbook to find the same people. The `dedupe_key` is
    # already monthly (see `training_currency.dedupe_key`), so a daily run would not
    # even produce a different row — it would only spend the time.
    #
    # **Monday, because that is when a week gets planned**, and 07:45, behind
    # `storage_sweep` at 07:30 which is the slowest thing this worker does and which
    # nothing depends on.
    #
    # `mistrigger_grace_time` is the daily sweeps' 3600 and not a week: a run missed
    # by more than an hour is picked up next Monday, and dragging in a stale one
    # would recompute a window that has moved.
    scheduler.add_task(
        recorded(session_factory, "training_currency", check_training_currency),
        CronTrigger(day_of_week="mon", hour=7, minute=45, timezone="Europe/Madrid"),
        id="training_currency",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Places you already fly from, WEEKLY, Mondays at 07:55 (#249, phase 7).
    #
    # **Weekly and behind the currency sweep**, and the two reasons are the ones
    # already written ten minutes up: a habit measured over a year cannot move by
    # more than one day's flying between two mornings, and this worker is limited
    # to one core, so two per-tenant sweeps starting in the same second is the
    # shape that makes a slow Monday look like an outage in `job_runs`.
    #
    # Idempotent by `dedupe_key`, and MORE strongly than its neighbours: that key
    # carries no date at all, so a field announced once is never announced again —
    # a suggestion is an invitation and not a warning (see the job's own
    # `dedupe_key`). A catch-up run after a restart therefore suggests nothing
    # twice, and `mistrigger_grace_time` is the daily sweeps' 3600 for the same
    # reason `training_currency` uses it rather than a week: a run missed by more
    # than an hour is picked up next Monday over a window that has barely moved.
    scheduler.add_task(
        recorded(session_factory, "spot_suggestions", check_spot_suggestions),
        CronTrigger(day_of_week="mon", hour=7, minute=55, timezone="Europe/Madrid"),
        id="spot_suggestions",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Does ENAIRE publish a service we do not know? WEEKLY, Mondays at 08:05
    # (2026-10-19). It lists two ArcGIS directories (`ENP`, where the natural spaces and
    # the TEST service of the future environmental UAS zones live, and `NSF_SRV`, where
    # the layer we read lives) and mails the owner ONCE per new name through the
    # watchdog's channel (`jobs/enaire_services.py`). **Weekly and not daily** because
    # what it waits for is a publication that ENAIRE makes a few times a year, and two
    # requests a week are all the directory should ever hear from us. Monday after the
    # per-tenant sweeps of 07:30-07:55 so it never competes with them on a worker
    # limited to one core. `mistrigger_grace_time` is the sweeps' 3600: a run missed by
    # more than an hour is picked up next Monday, and the state (`avisados`) is carried
    # by every pass, so a late one repeats nothing.
    scheduler.add_task(
        recorded(session_factory, "enaire_services_watch", watch_enaire_services),
        CronTrigger(day_of_week="mon", hour=8, minute=5, timezone="Europe/Madrid"),
        id="enaire_services_watch",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Map volume, daily. **It stopped watching Google's free tier on
    # 2026-08-13** (issue #212): with MapLibre + OpenFreeMap + PNOA there is no
    # tariff and no cliff, so it no longer warns about anything — it counts. It
    # is still not a quota, and it cannot be one: the map is how an operator
    # sees whether their point falls in a UAS zone. The id is kept for
    # `job_runs`'s history; see the header of `jobs/map_budget.py`.
    scheduler.add_task(
        recorded(session_factory, "map_budget", check_map_budget),
        CronTrigger(hour=7, minute=0, timezone="Europe/Madrid"),
        id="map_budget",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # AI gateway upkeep (aerset#610): both are no-ops unless AI_BACKEND=litellm. The
    # reconciliation runs after midnight UTC has closed the day it checks.
    scheduler.add_task(
        recorded(session_factory, "ai_keys_prune", prune_ai_keys),
        CronTrigger(minute=40, timezone="Europe/Madrid"),
        id="ai_keys_prune",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )
    scheduler.add_task(
        recorded(session_factory, "ai_spend_reconcile", reconcile_ai_spend),
        CronTrigger(hour=6, minute=30, timezone="Europe/Madrid"),
        id="ai_spend_reconcile",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Cost, daily. A number you only see on the 1st is one you learn about too
    # late to act on.
    #
    # **The id is still `margin_report` even though the report no longer
    # computes a margin** (issue #143: it published a rate-card revenue Stripe
    # does not charge). It is the key `job_runs` has months of history under and
    # the one named by `deployment.yaml` and by the singleton's CI gate;
    # renaming it would leave the dashboard showing a new job with no past
    # beside one that stopped existing.
    scheduler.add_task(
        recorded(session_factory, "margin_report", report_cost),
        CronTrigger(hour=7, minute=15, timezone="Europe/Madrid"),
        id="margin_report",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Storage sweep, daily and after the rest: it lists the whole bucket, which
    # is the slowest thing this worker does, and nothing depends on its result.
    #
    # **`report_storage` and not `sweep_storage`, and the id does not change.** The
    # wrapper is the garbage report's verdict —a ghost closes the row in `error`, an
    # orphan does not; the argument is at that function— and the id stays
    # `storage_sweep` because `job_runs` IS the series (§7.1 of the deletion
    # dossier) and a new id would have restarted the history on the very day the
    # history became the point.
    scheduler.add_task(
        recorded(session_factory, "storage_sweep", report_storage),
        CronTrigger(hour=7, minute=30, timezone="Europe/Madrid"),
        id="storage_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The history-export QUEUE's retention (§7.2 of the deletion dossier), and it
    # goes BEHIND `storage_sweep` on purpose: 07:30 is what takes the archive out of
    # the bucket, so at 07:45 a row is only ever retired once its object has already
    # gone that same morning. The invariant «the row never predeceases its object»
    # is true by construction here rather than by arithmetic — the period carries a
    # day of slack for it anyway.
    #
    # **The period is NOT written here**: it comes from
    # `aerset_domain.flight_export.HISTORY_EXPORT_ROW_KEPT_DAYS` and travels as a
    # parameter down to the statement that deletes.
    scheduler.add_task(
        recorded(session_factory, "history_export_sweep", sweep_history_exports),
        CronTrigger(hour=7, minute=45, timezone="Europe/Madrid"),
        id="history_export_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Unused extension credentials, daily. The API applies the same rule when it
    # validates, so this is not what closes the door: it is what leaves the row
    # MARKED as revoked so the studio does not show it as alive.
    scheduler.add_task(
        recorded(session_factory, "token_sweep", sweep_extension_tokens),
        CronTrigger(hour=5, minute=0, timezone="Europe/Madrid"),
        id="token_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Waiting list: apply the retention periods, daily and right after the
    # credential sweep. It is what turns «se borra a los N días» from a sentence
    # on a public page into something that happens — and since it deletes no
    # unsubscribe, it cannot leave anybody out of the suppression list.
    scheduler.add_task(
        recorded(session_factory, "waitlist_sweep", sweep_waitlist),
        CronTrigger(hour=5, minute=15, timezone="Europe/Madrid"),
        id="waitlist_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Contact: the same three periods, over the other public inbox (#216).
    # Behind the waiting list's because they are the same class of data —a
    # person BEFORE being a customer— and they are read together in the worker's
    # dashboard.
    #
    # There is no suppression list to respect here, so this sweep can take ANY
    # row: the three branches cover the three states and none is left immortal.
    # See `jobs/contact_sweep.py`.
    scheduler.add_task(
        recorded(session_factory, "contact_sweep", sweep_contact),
        CronTrigger(hour=5, minute=20, timezone="Europe/Madrid"),
        id="contact_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The studios' signed webhooks (#294, ADR-067): claim what is due and send it, every
    # minute. The retry schedule (30 s, 2 min, 10 min, 1 h, 6 h, 24 h) lives in
    # `aerset_domain.webhooks`; a minute is the finest it can be honoured at. The claim
    # carries a lease, so a worker that dies mid-send gives the deliveries back by itself.
    # See `jobs/webhook_delivery.py`.
    scheduler.add_task(
        recorded(session_factory, "webhook_delivery", deliver_webhooks),
        IntervalTrigger(seconds=60),
        id="webhook_delivery",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )

    # The delivery log's retention: finished deliveries older than a month, daily.
    scheduler.add_task(
        recorded(session_factory, "webhook_delivery_prune", prune_webhook_deliveries),
        CronTrigger(hour=5, minute=45, timezone="Europe/Madrid"),
        id="webhook_delivery_prune",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The rate-limit traffic light: throw away the windows that no longer decide
    # anything. Daily and behind the other two sweeps, because it is the
    # cheapest of the three —a table with no RLS, a `DELETE` by date— and the
    # least urgent: what it deletes is a row the next request would recreate
    # just the same.
    #
    # The cutoff is NOT written here: it comes out of `rate_limits.LIMITS` (see
    # the module).
    scheduler.add_task(
        recorded(session_factory, "rate_limit_sweep", sweep_rate_limit),
        CronTrigger(hour=5, minute=30, timezone="Europe/Madrid"),
        id="rate_limit_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The premium voice's phrase cache (#341, wave D): forgets a clip nobody has
    # heard in a month, at 05:35, next to the other platform sweeps.
    scheduler.add_task(
        recorded(session_factory, "voice_clip_sweep", sweep_voice_clips),
        CronTrigger(hour=5, minute=35, timezone="Europe/Madrid"),
        id="voice_clip_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The pre-flight video of «Rodando» (#370): the 30-day retention of the clip,
    # at 05:37 beside the voice cache. Rows first through its door, then the bucket.
    scheduler.add_task(
        recorded(session_factory, "preflight_video_retention", sweep_expired_videos),
        CronTrigger(hour=5, minute=37, timezone="Europe/Madrid"),
        id="preflight_video_retention",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The crew's voice notes (#372): their AUDIO goes after 30 days (the term the
    # privacy policy names); the row and the transcript stay with the session. Rows →
    # COMMIT → bucket, at 05:39, behind the pre-flight video's retention and ahead of
    # the storage sweep, which denounces any object a failed delete left behind.
    scheduler.add_task(
        recorded(session_factory, "voice_note_sweep", sweep_voice_notes),
        CronTrigger(hour=5, minute=39, timezone="Europe/Madrid"),
        id="voice_note_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The job board (#231): the five retention periods, at 05:40. Behind the
    # traffic light because it is the most expensive of the sweeps —five rules
    # over four tables— and the least urgent of the ones that delete personal
    # data: what it empties at ninety days has been alive for ninety days.
    #
    # **The periods are NOT written here**: they come out of
    # `aerset_domain.job_board` and travel as parameters down to the function
    # that deletes (see `jobs/job_board_sweep.py`).
    scheduler.add_task(
        recorded(session_factory, "job_board_sweep", sweep_job_board),
        CronTrigger(hour=5, minute=40, timezone="Europe/Madrid"),
        id="job_board_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # Job alerts (#231, F3), AFTER the retention sweep on purpose: 05:40 is what
    # moves a posting past its day to `expired`, and an alert must not announce a
    # shoot that has just been retired. It crosses the active `job_alerts`
    # against the published board and drops a notice on each matching person's
    # bell —and a mail, if they asked for one— idempotent by the dedupe index of
    # 0099, so it mails only what this run actually wrote. See
    # `jobs/job_alert_sweep.py`. It takes `session_factory` under that name.
    scheduler.add_task(
        recorded(session_factory, "job_alert_sweep", check_job_alerts),
        CronTrigger(hour=5, minute=45, timezone="Europe/Madrid"),
        id="job_alert_sweep",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # A PERSON's bell: the retention §7 bis.4 of the deletion dossier asked for, at
    # 05:50 (wave 83a). **LAST of the six that delete, and behind `job_alert_sweep`
    # (05:45) on purpose**: that pass WRITES into `user_notifications`, so reporting
    # after it means the three numbers describe the table as the morning left it.
    # Nothing it writes can be due —a bell minutes old is ninety days from its
    # period— so the order is about the report and not about correctness.
    #
    # **The periods are NOT written here**: they come from
    # `aerset_domain.notices.USER_NOTICE_{READ,UNREAD}_KEPT_DAYS`, where the
    # measurements that chose them live, and they travel as parameters down to the
    # statement that deletes (see `jobs/user_notice_sweep.py`).
    #
    # It walks the PEOPLE and cannot do anything else: 0099 refused this table a
    # platform reader, so there is no scan to do — and the `DELETE` needed a policy
    # of its own, which is migration 0128.
    scheduler.add_task(
        recorded(session_factory, "user_notice_sweep", sweep_user_notices),
        CronTrigger(hour=5, minute=50, timezone="Europe/Madrid"),
        id="user_notice_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The STUDIO's bell, at 05:55 (wave 84b). **LAST of the seven that delete**, right
    # behind the person's at 05:50 because the two are one decision read together —
    # §7 quinquies of the deletion dossier, which closes the last open item of
    # §7 quater.4.
    #
    # **No migration**: `notifications`'s `tenant_isolation` is `FOR ALL, TO public`
    # (0013), which is `history_export_jobs`'s shape and not `user_notifications`'s, so
    # `DELETE` was covered from the first day. Probed as an ordinary role, not with a
    # `SET ROLE` from the superuser owner.
    #
    # **The periods are NOT written here**: they come from
    # `aerset_domain.notices.STUDIO_NOTICE_{READ,UNREAD}_KEPT_DAYS`, and neither is
    # the set of classes it may touch — `STUDIO_RETIRED_KINDS`. That second parameter
    # is the whole of this job: three of the eight classes are re-minted nightly out of
    # a live condition, so deleting one retires nothing, restarts its clock, undoes a
    # dismissal and sends its mail again. All four measured; see the job's header.
    scheduler.add_task(
        recorded(session_factory, "notice_sweep", sweep_notices),
        CronTrigger(hour=5, minute=55, timezone="Europe/Madrid"),
        id="notice_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The PLATFORM assistant's transcript, at 06:00 (owner's decisions, 2026-09-17).
    # **LAST of the ones that delete**, behind the two bells, because what it removes
    # is the widest text this product stores: a platform conversation crosses every
    # tenant by construction.
    #
    # Its two deadlines are NOT written here — `aerset_domain.agent_admin` holds
    # them with their argument — and they are asymmetric on purpose: the conversation
    # goes at 90 days and an EXECUTED proposal survives it to 365, because that row is
    # the trace of who approved what. Order matters inside the job: proposals first,
    # sessions second, or the cascade would take proposals that had not reached their
    # own deadline and the narrow rule's count would be about something else.
    scheduler.add_task(
        recorded(session_factory, "agent_admin_sweep", sweep_agent_admin),
        CronTrigger(hour=6, minute=0, timezone="Europe/Madrid"),
        id="agent_admin_sweep",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The radio frequencies of Spain's aerodromes (issue #341), refreshed from
    # OurAirports' public-domain file for `GET /v1/geo/frequencies` and the live view
    # of a shoot. Once a day and OFF the hour (04:37): the file changes about once a
    # day and nobody reads it at night. All or nothing in one transaction, redirects
    # not followed, and a set that halves overnight is refused rather than applied —
    # all written in `jobs/aerodrome_frequencies.py`. Daily, so the watchdog's
    # default horizon (26 h) covers it without an entry of its own.
    scheduler.add_task(
        recorded(session_factory, "aerodrome_frequencies", refresh_aerodrome_frequencies),
        CronTrigger(hour=4, minute=37, timezone="Europe/Madrid"),
        id="aerodrome_frequencies",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The orbits of GPS, Galileo, GLONASS and BeiDou (issue #288), downloaded from
    # CelesTrak for `/v1/geo/gnss` and the shoot's traffic light. Twice a day and
    # OFF the hour (04:17 and 16:17): CelesTrak asks every machine to download
    # once per update and to spread its load, and twelve hours keeps the orbits at
    # most half a day old, which a sky plot cannot tell from fresh. The job itself
    # refuses to download twice inside two hours and stops at the first non-200
    # without retrying — both written in `jobs/gnss_elements.py` with the policy's
    # own words. Twice a day, so the watchdog's daily horizon (26 h) is two missed
    # runs plus slack and needs no entry of its own.
    scheduler.add_task(
        recorded(session_factory, "gnss_elements", refresh_gnss_elements),
        CronTrigger(hour="4,16", minute=17, timezone="Europe/Madrid"),
        id="gnss_elements",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=3600,
        coalesce=True,
    )

    # The bell, sent on by mail (issue #262). Every five minutes, and the number
    # is about what a bell IS rather than about load — an import that finished or
    # an archive that is ready is something somebody is waiting for, so an hourly
    # pass would make the mail useless for exactly the two classes the issue
    # names first. It is NOT a doorbell like the two queues below: those answer
    # somebody watching a screen, and this one deliberately WAITS so that three
    # bells rung in the same minute arrive as one message instead of three.
    #
    # `mistrigger_grace_time` short and `coalesce` on, the shape of the queue
    # passes and not of the daily sweeps: a missed run is picked up by the next
    # one within five minutes, and dragging a stale one in would only re-scan a
    # set that has moved.
    #
    # **It never raises**, and a failed send changes nothing: the bell is already
    # written and stays on the panel. See `jobs/notice_mail.py`.
    scheduler.add_task(
        recorded(session_factory, "notice_mail", mail_notices),
        IntervalTrigger(seconds=NOTICE_MAIL_INTERVAL_S),
        id="notice_mail",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )

    # The same bell, on the LOCK SCREEN of the phone in the field (issue #263).
    # Every TWO minutes and not five, and the difference is what the channel is
    # for: somebody holding a phone while an import finishes. It sends ONE push
    # per notice where the mail groups a person's into one message — a push is an
    # interruption with one line, and «tienes 3 avisos» is an interruption that
    # has told the reader nothing.
    #
    # **A pass costs one query per person WITH A HANDSET**, not per account: the
    # sweep starts from `app_platform_push_tokens()`, so a cluster where nobody
    # has installed the app does one query and stops. That is why two minutes is
    # affordable here and five is the right number for the mail, which walks 951
    # accounts.
    #
    # `mistrigger_grace_time` short and `coalesce` on, the shape of the queue
    # passes: a missed run is picked up by the next one within two minutes, and
    # dragging a stale one in would only re-scan a set that has moved — and, on
    # this channel, would buzz a phone about something already dealt with.
    #
    # **It never raises**, and a failed send changes nothing: the bell is already
    # written and stays on the panel. See `jobs/notice_push.py`.
    scheduler.add_task(
        recorded(session_factory, "notice_push", push_notices),
        IntervalTrigger(seconds=NOTICE_PUSH_INTERVAL_S),
        id="notice_push",
        kwargs={"session_factory": session_factory},
        mistrigger_grace_time=60,
        coalesce=True,
    )

    # The DJI import (issues #242, #243). It is the only job here that answers to
    # somebody WAITING: a pilot uploads a record and watches the screen for the
    # proposal, so a daily cron would be a feature that works tomorrow.
    #
    # **This sweep is no longer the MECHANISM: it is the safety net** (2026-09-09).
    # It ran every five minutes and that was the only thing that started an import,
    # so a pilot waited up to five minutes for the reading to BEGIN — «una locura
    # de UX», and correct. What starts an import now is the doorbell below; this
    # pass catches what the doorbell could not deliver (a `NOTIFY` sent while this
    # process was restarting, a listening connection that dropped, a row written by
    # anything that is not the API) and it also runs the daily purge of unconfirmed
    # proposals, which nothing else does.
    #
    # **The period is NOT written here**: it is `djilog.QUEUE_SWEEP_S` (60 s), where
    # the reasoning lives — the discipline `contact_sweep` and `job_board_sweep`
    # already follow with their retention periods.
    #
    # `mistrigger_grace_time` is SHORT and `coalesce` still on: a missed pass is
    # picked up by the next one within a minute, and dragging in a stale one
    # would only re-run a queue that has moved. Same shape as the watchdog's, and
    # the opposite of the daily sweeps'.
    #
    # **It never raises**: a failure is a row with a key on it, because the DJI
    # import is not load-bearing (the key can be revoked at any time). See the
    # job's header.
    dji_pass = recorded(session_factory, "dji_import", import_dji_logs)
    scheduler.add_task(
        dji_pass,
        IntervalTrigger(seconds=QUEUE_SWEEP_S),
        id="dji_import",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )

    # The history export (issue #248). **This sweep stopped being the MECHANISM
    # on 2026-09-09 and became the safety net** (issue #259), the same move the
    # import made: a PDF of a filtered book is composed in 83 ms and took 66 s to
    # arrive in staging, all of it queue. What starts an export now is the doorbell
    # registered below; this pass catches what the doorbell could not deliver — a
    # `NOTIFY` sent while this process was restarting, a listening connection that
    # dropped, a row written by anything that is not the API. See the job's header.
    #
    # **The same period as the import's on purpose**: `djilog.QUEUE_SWEEP_S` means
    # «how long a queued row may sit», and this queue has no reason to be answered
    # on a different scale. It is NOT a second constant that happens to have the
    # same value — that is how two numbers with one meaning start to disagree.
    #
    # `mistrigger_grace_time` short and `coalesce` on, the same shape as the
    # import's: a missed pass is picked up within a minute and dragging in a stale
    # one would only re-run a queue that has moved.
    #
    # **It never raises**: a failure is a row with a key on it and a bell that says
    # so, because nothing in this product depends on an archive existing.
    export_pass = recorded(session_factory, "history_export", export_histories)
    scheduler.add_task(
        export_pass,
        IntervalTrigger(seconds=QUEUE_SWEEP_S),
        id="history_export",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )

    # The watchdog, hourly. It is the job that turns `job_runs` from a datum
    # somebody has to go and look at into an email that arrives — see
    # `jobs/watchdog.py`.
    #
    # **Hourly and not every quarter of an hour**, even though querying costs
    # next to nothing: what it watches moves on scales of hours and days (a
    # daily job that fails twice takes two days to be a pattern), so tightening
    # the frequency would not bring the warning forward by a single minute and
    # would multiply by four the rows of the very table this job reads.
    #
    # A short `mistrigger_grace_time` on purpose, the other way round from the
    # daily ones: a missed watchdog run is picked up by the next one within the
    # hour, and dragging in the one from a while ago would only serve to warn
    # about a stale state.
    # The health of the services we depend on (`/estado`, 2026-10-01). Every
    # `SERVICE_HEALTH_INTERVAL_S` (five minutes by default): status pages, HEADs and
    # metadata documents only, never a call that costs money — the catalog and the
    # rules are in `aerset_domain/services_catalog.py` and `service_health.py`. It
    # writes `service_checks` (0151) and, when a reading is SUSTAINED, mails through
    # the watchdog's own channel (`jobs/service_health.py::alert_sustained`).
    # Interval-shaped like the two notice passes: short grace, `coalesce` on — a
    # missed pass is picked up by the next one, and a stale one only re-measures.
    scheduler.add_task(
        recorded(session_factory, "service_health", check_services),
        IntervalTrigger(seconds=settings.service_health_interval_s),
        id="service_health",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )

    # What each provider's OWN usage API says (ElevenLabs today), kept as a snapshot
    # for `/consumo` so the panel never calls the provider and the key stays here
    # (`jobs/provider_usage.py`). Hourly: one GET, never a call that spends credits.
    scheduler.add_task(
        recorded(session_factory, "provider_usage", snapshot_provider_usage),
        IntervalTrigger(seconds=SNAPSHOT_INTERVAL_S),
        id="provider_usage",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=600,
        coalesce=True,
    )

    scheduler.add_task(
        recorded(session_factory, "watchdog", watch),
        IntervalTrigger(hours=1),
        id="watchdog",
        # `process_started_at` is what lets the watchdog tell a run that belongs to a
        # DEAD process from one of this process's that is hung (issue #488).
        kwargs={"factory": session_factory, "process_started_at": PROCESS_STARTED_AT},
        mistrigger_grace_time=300,
        coalesce=True,
    )

    # Liveness. Every minute, because the question it answers is "is this thing
    # running right now" and a five-minute beat makes a dead worker look healthy
    # for five minutes. Not `recorded()` — see recording.heartbeat.
    #
    # It also publishes the registered job list, which is the only way to notice
    # that a scheduled job quietly stopped being scheduled: no runs and no error
    # reads exactly like no work due.
    #
    # **It is taken from the scheduler itself, never written by hand.** Written
    # by hand it fell behind: `token_sweep` was added up here and this list was
    # not, so the dashboard marked it «no programado» in red while it had been
    # running every night for months — the same class of lie as issue #126. This
    # line goes AFTER registering the jobs and BEFORE the heartbeat, which is
    # the only one that does not announce itself.
    scheduled_jobs = sorted(t.id for t in scheduler.get_tasks())
    scheduler.add_task(
        heartbeat,
        IntervalTrigger(minutes=1),
        id="heartbeat",
        kwargs={"factory": session_factory, "jobs": scheduled_jobs},
        coalesce=True,
    )

    # **Before `scheduler.start()`, and not a line later** (issue #488): a cron that was
    # missed while the pod was down fires the moment the scheduler starts, so from the
    # next line on this process has `job_runs` rows of its own and «every open row is a
    # previous process's» stops being true. Here it is, and the sweep needs no clock.
    #
    # What it closes is what no code of the dead process could: a SIGKILL, an OOM kill, a
    # lost node. (A polite stop closes its own rows — `recorded()` catches the cancel.)
    # In pro on 2026-10-19 it is what clears four rows `running` since 2026-10-08. A
    # failure here is a log line: the worker starting matters more than its ledger.
    try:
        await close_interrupted(session_factory)
    except Exception as exc:
        log.warning("job_run_interrupted_sweep_failed", error=str(exc)[:300])

    scheduler.start()
    log.info("worker_started", jobs=[t.id for t in scheduler.get_tasks()])

    # --- The doorbell (issues #242, #243) ------------------------------------
    #
    # A background task and NOT a scheduled job, because it is not periodic: it
    # sits on a `LISTEN` and runs a pass when the API rings after writing a row.
    # Why a Postgres notification and not an HTTP endpoint on this process is
    # argued in the header of `jobs/dji_import.py`; what matters here is what it
    # is handed and what it is not.
    #
    # **It gets `dji_pass`, the SAME `recorded(...)` wrapper the sweep uses**, so
    # a doorbell pass leaves its `job_runs` row like any other. Handing it the raw
    # function would make the dashboard show a job doing nothing all day while it
    # was doing all of the work — the class of lie issue #126 cost four days to.
    #
    # It is deliberately NOT registered with the scheduler, so it does not appear
    # in `scheduled_jobs` and the heartbeat does not report it as a scheduled job
    # that never runs. It never returns and never raises; see its docstring.
    doorbell = asyncio.create_task(listen_for_imports(session_factory, dji_pass))
    # And the SECOND doorbell (issue #259), for the history export queue. Same
    # event loop and no second thread: another `asyncio` task whose whole body is
    # waiting on a socket, holding one dedicated connection of its own. It is a
    # second task and not a second channel on the first one because a notification
    # carries no filter — one channel for two queues would run an export pass on
    # every record somebody uploads and an import pass on every archive somebody
    # asks for. It gets `export_pass`, the SAME `recorded(...)` wrapper the sweep
    # uses, for the reason written above.
    export_doorbell = asyncio.create_task(listen_for_exports(session_factory, export_pass))
    # The THIRD queue (issue #273): the catalogue's 3D models. Same dance —
    # a sweep as the net and a doorbell as the mechanism — through the shared
    # listener, which is the first thing in this file that does not carry its
    # own copy of it.
    models_pass = recorded(session_factory, "catalog_models", optimize_catalog_models)
    scheduler.add_task(
        models_pass,
        IntervalTrigger(seconds=CATALOG_MODEL_SWEEP_S),
        id="catalog_models",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )
    models_doorbell = asyncio.create_task(
        listen_on(CATALOG_MODEL_CHANNEL, session_factory, models_pass, name="catalog_models")
    )
    # The FOURTH queue (#370): the pre-flight video's reading. Same shape as the
    # third — the sweep is the net, the doorbell the mechanism — because somebody
    # IS looking at a screen that says «Analizando el vídeo…».
    video_pass = recorded(session_factory, "preflight_video", read_preflight_videos)
    scheduler.add_task(
        video_pass,
        IntervalTrigger(seconds=QUEUE_SWEEP_S),
        id="preflight_video",
        kwargs={"factory": session_factory},
        mistrigger_grace_time=120,
        coalesce=True,
    )
    video_doorbell = asyncio.create_task(
        listen_on(PREFLIGHT_VIDEO_CHANNEL, session_factory, video_pass, name="preflight_video")
    )
    # Beat immediately rather than waiting a minute: a worker that just came up
    # is exactly when someone is looking at the panel to see whether it came up.
    await heartbeat(session_factory, scheduled_jobs)

    # --- Ops dashboard (:8002) ----------------------------------------------
    # Empty password → deny-all: the dashboard exposes run/pause/remove, so it
    # is never left open.
    def _verify(username: str, password: str) -> User | None:
        if not settings.dashboard_password:
            return None
        ok = secrets.compare_digest(username, settings.dashboard_user) and secrets.compare_digest(
            password, settings.dashboard_password
        )
        return User(id="owner", name=username, is_admin=True) if ok else None

    if not settings.dashboard_password:
        log.warning("dashboard_locked_no_password", hint="set DASHBOARD_PASSWORD")

    log_storage = FileLogStorage(f"{settings.worker_log_dir}/dashboard-logs.jsonl")
    admin = AsynczAdmin(
        enable_login=True,
        backend=SimpleUsernamePasswordBackend(verify=_verify),
        scheduler=scheduler,
        include_session=True,
        include_cors=True,
        log_storage=log_storage,
    )
    # **Building the dashboard application UNDOES the logging setup.**
    # Lilya —which the Asyncz dashboard is built on— applies its own
    # configuration on instantiation and replaces the root handler with its own.
    # The symptom is subtle and that is why it is worth naming: the process
    # starts in JSON and, from here on, our lines come out as a Python `dict`
    # inside Lilya's format —`[08:26:58] INFO in main: {'port': 8002, ...}`—
    # which no aggregator splits into fields. It is the two-format stream all of
    # this came to fix, back again, and only from the dashboard's start-up on.
    #
    # And mind the ORDER: redoing it after `AsynczAdmin(...)` is not enough. The
    # Lilya application is not built in the constructor but in `get_asgi_app()`,
    # so the setup has to be redone AFTER this line. With the call nested inside
    # `uvicorn.Config(...)` it ran later and trampled it again.
    panel_asgi = admin.get_asgi_app(with_url_prefix=True)
    _montar_logs()
    server = uvicorn.Server(
        uvicorn.Config(
            # The dashboard logs its requests too, and in the same format as the
            # other two services. `/static` goes to DEBUG along with the probe:
            # it is a screen, and one line per icon says nothing. `Healthz` sits
            # INSIDE the logger so the probe still gets its DEBUG line, and
            # outside the panel so the kubelet needs no login.
            RequestLogMiddleware(Healthz(panel_asgi), quiet_prefixes=(HEALTHZ_PATH, "/static")),
            host="0.0.0.0",
            port=settings.dashboard_port,
            # `access_log=False`: `RequestLogMiddleware` already writes one line
            # per request with its `request_id`, so uvicorn's own line was the
            # same request twice, and at INFO even for the probe. What it had
            # that ours lacks is the client address, which behind a
            # port-forward is always 127.0.0.1.
            access_log=False,
            # `log_config=None` on purpose. By default uvicorn applies its
            # `dictConfig`, which puts ITS handlers on `uvicorn*` and cuts their
            # propagation: its lines would leave the common setup and we would be
            # back to two formats. With `None` it touches nothing and inherits
            # the root.
            log_config=None,
            log_level=settings.log_level.lower(),
            lifespan="off",
        )
    )
    log.info("dashboard_starting", port=settings.dashboard_port, login=True)
    try:
        await server.serve()
    finally:
        # The doorbells first: each holds a connection of its own and can run a
        # pass, so cancelling them before the scheduler stops means nothing new
        # starts while the queues are being put down.
        for bell in (doorbell, export_doorbell, models_doorbell, video_doorbell):
            bell.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await bell
        scheduler.shutdown(wait=True)
        log.info("worker_stopped")


def entrypoint() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    entrypoint()
