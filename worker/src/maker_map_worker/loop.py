"""Claim → heartbeat while working → complete or fail; idle backoff; graceful stop."""

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine

import httpx

from .api_client import ApiClient, DraftRejected, Job, JobLost, JobResult
from .fetch import FetchError
from .resolve import BadInput

log = logging.getLogger(__name__)

Process = Callable[[Job], Coroutine[object, object, JobResult]]


class Worker:
    def __init__(
        self,
        api: ApiClient,
        process: Process,
        heartbeat_seconds: float,
        idle_min_seconds: float,
        idle_max_seconds: float,
    ) -> None:
        self._api = api
        self._process = process
        self._heartbeat_seconds = heartbeat_seconds
        self._idle_min = idle_min_seconds
        self._idle_max = idle_max_seconds
        self.stopping = asyncio.Event()

    def stop(self) -> None:
        self.stopping.set()

    async def run_forever(self) -> None:
        idle = self._idle_min
        while not self.stopping.is_set():
            try:
                handled = await self.run_once()
            except (httpx.HTTPError, ValueError) as exc:
                # A restarting or failing API must not stop the worker; back off and retry.
                log.warning("API request failed: %s", exc)
                handled = False
            if handled:
                idle = self._idle_min
                continue
            await self._sleep(idle)
            idle = min(idle * 2, self._idle_max)

    async def run_once(self) -> bool:
        """Claim and process one job; False when there was nothing to claim."""
        job = await self._api.claim()
        if job is None:
            return False
        log.info("claimed job %s (%s, attempt %s)", job.id, job.kind, job.attempts)
        await self.handle(job)
        return True

    async def handle(self, job: Job) -> None:
        work = asyncio.create_task(self._process(job))
        beat = asyncio.create_task(self._heartbeat(job.id))
        done, _ = await asyncio.wait({work, beat}, return_when=asyncio.FIRST_COMPLETED)
        if beat in done:
            work.cancel()
            try:
                await work
            except asyncio.CancelledError:
                pass
            except Exception:
                # The lease is already gone, so whatever the job raised has no one to report to.
                log.exception("job %s failed after its lease was lost", job.id)
            log.warning("job %s lost: %s", job.id, beat.exception())
            return
        beat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beat
        await self._report(job, work)

    async def _report(self, job: Job, work: "asyncio.Task[JobResult]") -> None:
        try:
            try:
                result = work.result()
            except BadInput as exc:
                await self._api.fail(job.id, f"bad input: {exc}", retryable=False)
                return
            except FetchError as exc:
                await self._api.fail(job.id, str(exc), retryable=exc.retryable)
                return
            except httpx.HTTPError as exc:
                await self._api.fail(
                    job.id, f"{type(exc).__name__}: {exc}", retryable=True
                )
                return
            except Exception as exc:
                # The job boundary: an unexpected error must fail this job, not kill the worker.
                log.exception("job %s crashed", job.id)
                await self._api.fail(
                    job.id, f"{type(exc).__name__}: {exc}", retryable=False
                )
                return
            try:
                response = await self._api.complete(job.id, result)
            except DraftRejected as exc:
                log.error("job %s: %s", job.id, exc)
                await self._api.fail(job.id, str(exc), retryable=False)
                return
            draft = response.get("draft")
            draft_id = draft.get("id") if isinstance(draft, dict) else None
            log.info(
                "job %s done (%s), draft %s",
                job.id,
                result.get("resolved_kind") or job.kind,
                draft_id,
            )
        except JobLost as exc:
            log.warning("job %s lost before reporting: %s", job.id, exc)
        except (httpx.HTTPError, ValueError) as exc:
            # The lease runs out and the API requeues the job, so nothing is lost.
            log.warning("job %s: could not report the result: %s", job.id, exc)

    async def _heartbeat(self, job_id: int) -> None:
        """Renew the lease until cancelled; returns (raising JobLost) only if the job was lost."""
        while True:
            await asyncio.sleep(self._heartbeat_seconds)
            try:
                await self._api.heartbeat(job_id)
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                # The lease lasts 10 minutes, so a missed beat is not yet a lost job.
                log.warning("heartbeat for job %s failed: %s", job_id, exc)

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.stopping.wait(), timeout=seconds)
