"""Dr Doom aiohttp sample service with four shutdown modes and keep-alive drain control (A01-A09)."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
import uuid
from typing import Any

from aiohttp import web

from sample_service.config import ServiceConfig, ShutdownMode
from sample_service.evidence import EvidenceLogger
from sample_service.policy import (
    BoundedPolicyEvaluator,
    PolicyAdapter,
    PolicyDecision,
    load_policy_adapter,
)

MAX_WORK_DURATION_MS = 60_000


class SampleServiceController:
    """Manages HTTP endpoints, in-flight request tracking, preStop evaluation, and SIGTERM execution."""

    def __init__(
        self,
        config: ServiceConfig,
        *,
        policy_adapter: PolicyAdapter | None = None,
        remote_policy_adapter: PolicyAdapter | None = None,
        evidence: EvidenceLogger | None = None,
    ) -> None:
        self.config = config
        self.evidence = evidence or EvidenceLogger(config)
        resolved_adapter = policy_adapter if policy_adapter is not None else load_policy_adapter(config)
        self.evaluator = BoundedPolicyEvaluator(
            config,
            adapter=resolved_adapter,
            remote_adapter=remote_policy_adapter,
        )

        self.ready: bool = True
        self.draining: bool = False
        self.closing_keepalive: bool = False
        self.accepting_work: bool = True
        self.decision: PolicyDecision | None = None

        self._prestop_lock = asyncio.Lock()
        self._sigterm_started = False
        self._in_flight: dict[str, asyncio.Task[Any]] = {}
        self._drained_event = asyncio.Event()
        self._drained_event.set()
        self._shutdown_complete_event = asyncio.Event()
        self._exit_code: int = 0

        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._app = self._build_app()

    @property
    def app(self) -> web.Application:
        return self._app

    @property
    def in_flight_count(self) -> int:
        return len(self._in_flight)

    @property
    def shutdown_complete_event(self) -> asyncio.Event:
        return self._shutdown_complete_event

    @property
    def exit_code(self) -> int:
        return self._exit_code

    def _build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/healthz", self.handle_healthz)
        app.router.add_get("/readyz", self.handle_readyz)
        app.router.add_get("/work", self.handle_work)
        app.router.add_post("/work", self.handle_work)
        app.router.add_get("/work/{duration_ms}", self.handle_work)
        app.router.add_get("/lifecycle/prestop", self.handle_prestop)
        app.router.add_post("/lifecycle/prestop", self.handle_prestop)
        app.router.add_get("/lifecycle/evidence", self.handle_evidence)
        return app

    def _should_close_connection(self, *, is_work: bool = False) -> bool:
        return self.draining or (is_work and self.closing_keepalive)

    def _apply_common_headers(
        self,
        response: web.StreamResponse,
        request_id: str | None = None,
        *,
        is_work: bool = False,
    ) -> bool:
        response.headers["X-Pod-UID"] = self.config.pod_uid
        response.headers["X-Run-Context"] = self.config.run_context.value
        if request_id:
            response.headers["X-Request-ID"] = request_id
        connection_close_sent = False
        if self._should_close_connection(is_work=is_work):
            # A06: Send Connection: close on HTTP/1.1 responses during drain and (for /work in
            # draining modes) once preStop begins so pooled clients shed old-pod sockets cleanly
            # before SIGTERM closes idle connections.
            response.headers["Connection"] = "close"
            response.force_close()
            connection_close_sent = True
        return connection_close_sent

    async def handle_healthz(self, request: web.Request) -> web.Response:
        resp = web.json_response(
            {
                "status": "alive",
                "pod_uid": self.config.pod_uid,
                "ready": self.ready,
                "draining": self.draining,
                "in_flight": self.in_flight_count,
            }
        )
        self._apply_common_headers(resp)
        return resp

    async def handle_readyz(self, request: web.Request) -> web.Response:
        status = 200 if self.ready else 503
        resp = web.json_response(
            {
                "status": "ready" if self.ready else "not_ready",
                "pod_uid": self.config.pod_uid,
                "draining": self.draining,
                "in_flight": self.in_flight_count,
            },
            status=status,
        )
        self._apply_common_headers(resp)
        return resp

    def _extract_request_id(self, request: web.Request) -> str:
        header_id = request.headers.get("X-Request-ID")
        if header_id and header_id.strip():
            return header_id.strip()
        query_id = request.query.get("request_id")
        if query_id and query_id.strip():
            return query_id.strip()
        return f"req-{uuid.uuid4().hex[:12]}"

    async def _extract_duration_ms(self, request: web.Request) -> int:
        raw: Any = request.match_info.get("duration_ms") or request.query.get("duration_ms")
        if raw is None and request.method == "POST" and request.can_read_body:
            try:
                body = await request.json()
                if isinstance(body, dict):
                    raw = body.get("duration_ms")
            except Exception:
                pass
        if raw is None or raw == "":
            return 50
        try:
            duration = int(float(raw))
        except (TypeError, ValueError) as exc:
            raise web.HTTPBadRequest(text=f"Invalid duration_ms: {raw!r}") from exc
        if duration < 0 or duration > MAX_WORK_DURATION_MS:
            raise web.HTTPBadRequest(
                text=f"duration_ms must be between 0 and {MAX_WORK_DURATION_MS}, got {duration}"
            )
        return duration

    async def handle_work(self, request: web.Request) -> web.Response:
        request_id = self._extract_request_id(request)
        duration_ms = await self._extract_duration_ms(request)

        if not self.accepting_work:
            self.evidence.emit(
                "request_rejected",
                request_id=request_id,
                planned_duration_ms=duration_ms,
                http_status=503,
                reason="draining_stop_accepting",
            )
            resp = web.json_response(
                {
                    "error": "service_draining",
                    "request_id": request_id,
                    "pod_uid": self.config.pod_uid,
                },
                status=503,
            )
            resp.headers["Connection"] = "close"
            resp.force_close()
            self._apply_common_headers(resp, request_id=request_id)
            return resp

        task = asyncio.current_task()
        assert task is not None
        self._in_flight[request_id] = task
        self._drained_event.clear()

        started = time.monotonic()
        client_conn_hdr = request.headers.get("Connection", "").lower()
        client_keep_alive = client_conn_hdr != "close"

        self.evidence.emit(
            "request_accepted",
            request_id=request_id,
            planned_duration_ms=duration_ms,
            client_keep_alive=client_keep_alive,
            in_flight_count=self.in_flight_count,
        )

        aborted = False
        connection_close_sent = False
        http_status = 200
        try:
            if duration_ms > 0:
                await asyncio.sleep(duration_ms / 1000.0)
            actual_ms = round((time.monotonic() - started) * 1000.0, 3)
            will_close = self._should_close_connection(is_work=True)
            resp = web.json_response(
                {
                    "status": "completed",
                    "request_id": request_id,
                    "pod_uid": self.config.pod_uid,
                    "identity": self.config.identity,
                    "run_context": self.config.run_context.value,
                    "planned_duration_ms": duration_ms,
                    "actual_duration_ms": actual_ms,
                    "draining": self.draining,
                    "closing_keepalive": self.closing_keepalive,
                    "connection_close_sent": will_close,
                },
                status=200,
            )
            connection_close_sent = self._apply_common_headers(resp, request_id=request_id, is_work=True)
            return resp
        except asyncio.CancelledError:
            aborted = True
            http_status = 0
            raise
        finally:
            self._in_flight.pop(request_id, None)
            if not self._in_flight:
                self._drained_event.set()
            actual_ms = round((time.monotonic() - started) * 1000.0, 3)
            self.evidence.emit(
                "request_completed",
                request_id=request_id,
                planned_duration_ms=duration_ms,
                actual_duration_ms=actual_ms,
                http_status=http_status,
                connection_close_sent=connection_close_sent,
                aborted=aborted,
                in_flight_count=self.in_flight_count,
            )

    def _emit_decision(self, decision: PolicyDecision, **extra: Any) -> None:
        """Log the applied shutdown decision once (A07). B compares `variant` (assigned arm)
        with `applied_mode` to flag and exclude mismatched rehearsals."""
        self.evidence.emit(
            "shutdown_mode_applied",
            applied_mode=decision.mode.value,
            variant=decision.variant,
            experiment_id=decision.experiment_id,
            prestop_sleep_seconds=decision.prestop_sleep_seconds,
            effective_prestop_sleep_seconds=decision.effective_prestop_sleep_seconds,
            drain_timeout_seconds=decision.drain_timeout_seconds,
            evaluation_source=decision.evaluation_source,
            cache_revision=decision.cache_revision,
            exposure_status=decision.exposure_status,
            evaluation_duration_ms=decision.evaluation_duration_ms,
            remote_fallback_used=decision.remote_fallback_used,
            remote_fallback_duration_ms=decision.remote_fallback_duration_ms,
            raw_mode=decision.raw_mode,
            clamped=decision.clamped,
            clamp_notes=list(decision.clamp_notes),
            fallback_reason=decision.fallback_reason,
            **extra,
        )

    async def handle_prestop(self, request: web.Request) -> web.Response:
        """Kubernetes HTTP preStop hook: evaluates Flagsmith policy at shutdown time (A02, A03)."""
        async with self._prestop_lock:
            self.evidence.emit("prestop_received", in_flight_count=self.in_flight_count)
            if self.decision is None:
                self.decision = await self.evaluator.evaluate()
                self._emit_decision(self.decision)

            decision = self.decision
            # A06: For both draining modes, start sending Connection: close on /work responses as
            # soon as preStop fires so pooled HTTP/1.1 clients (aiohttp/httpx) stop pinning sockets
            # to the terminating pod during prestop_sleep and migrate cleanly to the new pod before
            # SIGTERM closes idle connections. Control `prestop_sleep` leaves keep-alive untouched.
            if decision.mode in (ShutdownMode.SLEEP_THEN_DRAIN, ShutdownMode.DRAIN_THEN_EXIT):
                self.closing_keepalive = True

            # A02: Only prestop_sleep and sleep_then_drain sleep during preStop.
            # Keep accepting traffic during preStop sleep so endpoint removal propagates cleanly.
            if decision.mode in (ShutdownMode.PRESTOP_SLEEP, ShutdownMode.SLEEP_THEN_DRAIN):
                sleep_s = decision.effective_prestop_sleep_seconds
                self.evidence.emit(
                    "prestop_sleep_started",
                    applied_mode=decision.mode.value,
                    configured_seconds=decision.prestop_sleep_seconds,
                    effective_seconds=sleep_s,
                    closing_keepalive=self.closing_keepalive,
                    in_flight_count=self.in_flight_count,
                )
                sleep_started = time.monotonic()
                if sleep_s > 0:
                    await asyncio.sleep(sleep_s)
                self.evidence.emit(
                    "prestop_sleep_completed",
                    applied_mode=decision.mode.value,
                    actual_ms=round((time.monotonic() - sleep_started) * 1000.0, 3),
                    in_flight_count=self.in_flight_count,
                )

            resp = web.json_response(
                {
                    "status": "prestop_complete",
                    "decision": decision.to_dict(),
                }
            )
            self._apply_common_headers(resp)
            return resp

    async def handle_evidence(self, request: web.Request) -> web.Response:
        resp = web.json_response(
            {
                "schema_version": 1,
                "pod_uid": self.config.pod_uid,
                "identity": self.config.identity,
                "run_context": self.config.run_context.value,
                "ready": self.ready,
                "draining": self.draining,
                "closing_keepalive": self.closing_keepalive,
                "accepting_work": self.accepting_work,
                "in_flight_count": self.in_flight_count,
                "decision": self.decision.to_dict() if self.decision else None,
                "events": self.evidence.events(),
            }
        )
        self._apply_common_headers(resp)
        return resp

    def _close_idle_keepalive_connections(self) -> int:
        """Close idle HTTP/1.1 keep-alive connections without interrupting active requests (A06).

        Verified against aiohttp 3.14.5:
        `RequestHandler.close()` sets `_close = True` and cancels `_waiter` if waiting on an
        idle keep-alive socket, leaving `_request_in_progress` handlers untouched.
        """
        if self._runner is None or self._runner.server is None:
            return 0
        closed_idle = 0
        for conn in list(self._runner.server.connections):
            is_active = bool(getattr(conn, "_request_in_progress", False))
            conn.close()
            if not is_active:
                closed_idle += 1
        return closed_idle

    def _abort_all_connections(self) -> int:
        """Forcefully abort open connections on immediate non-draining exit (none / prestop_sleep)."""
        aborted = 0
        if self._runner is not None and self._runner.server is not None:
            for conn in list(self._runner.server.connections):
                transport = getattr(conn, "transport", None)
                if transport is not None:
                    transport.abort()
                else:
                    conn.force_close()
                aborted += 1
        for task in list(self._in_flight.values()):
            if not task.done():
                task.cancel()
        return aborted

    async def _stop_listening(self) -> None:
        if self._site is not None and self.config.stop_listening_on_drain:
            try:
                await self._site.stop()
            except Exception:
                pass
            self._site = None

    async def handle_sigterm(self) -> PolicyDecision:
        """Execute SIGTERM shutdown behavior using the decision captured in preStop (A02, A03, A04, A06)."""
        if self._sigterm_started:
            await self._shutdown_complete_event.wait()
            assert self.decision is not None
            return self.decision
        self._sigterm_started = True

        evaluated_before_sigterm = self.decision is not None
        if self.decision is None:
            # Defensive fallback if SIGTERM arrived without preStop (e.g., local process kill).
            self.decision = await self.evaluator.evaluate()
            self._emit_decision(self.decision, evaluated_on_sigterm_fallback=True)

        decision = self.decision
        self.evidence.emit(
            "sigterm_received",
            applied_mode=decision.mode.value,
            decision_already_evaluated=evaluated_before_sigterm,
            in_flight_count=self.in_flight_count,
        )

        if decision.mode in (ShutdownMode.NONE, ShutdownMode.PRESTOP_SLEEP):
            # A02: `none` and `prestop_sleep` exit on SIGTERM without draining active requests.
            self.ready = False
            self.accepting_work = False
            self.evidence.emit(
                "readiness_changed",
                ready=False,
                reason=f"sigterm_{decision.mode.value}",
            )
            remaining = self.in_flight_count
            await self._stop_listening()
            aborted_conns = self._abort_all_connections()
            await asyncio.sleep(0)
            flush_ms, flush_err = await self.evaluator.close(timeout_seconds=2.0)
            self.evidence.emit(
                "process_exiting",
                exit_code=0,
                applied_mode=decision.mode.value,
                remaining_in_flight=remaining,
                aborted_connections=aborted_conns,
                policy_flush_duration_ms=flush_ms,
                policy_flush_error=flush_err,
            )
            self._exit_code = 0
            self._shutdown_complete_event.set()
            return decision

        # A02 + A04 + A06: `sleep_then_drain` and `drain_then_exit`.
        # Fail readiness, stop accepting new work, close idle keep-alive connections without
        # interrupting active requests, send Connection: close on in-flight responses, and
        # wait up to drain_timeout_seconds.
        self.ready = False
        self.draining = True
        self.closing_keepalive = True
        self.accepting_work = False
        self.evidence.emit(
            "readiness_changed",
            ready=False,
            reason=f"drain_start_{decision.mode.value}",
        )

        await self._stop_listening()
        # Yield once so requests already accepted before stop_listening enter handlers.
        await asyncio.sleep(0)
        idle_closed = self._close_idle_keepalive_connections()
        self.evidence.emit(
            "stop_accepting_started",
            applied_mode=decision.mode.value,
            in_flight_count=self.in_flight_count,
            idle_connections_closed=idle_closed,
        )

        drain_start = time.monotonic()
        self.evidence.emit(
            "drain_started",
            applied_mode=decision.mode.value,
            in_flight_count=self.in_flight_count,
            drain_timeout_seconds=decision.drain_timeout_seconds,
        )

        timed_out = False
        if self.in_flight_count > 0:
            try:
                await asyncio.wait_for(
                    self._drained_event.wait(),
                    timeout=decision.drain_timeout_seconds,
                )
            except asyncio.TimeoutError:
                timed_out = True

        # Allow aiohttp one loop turn to flush the final bytes of just-completed responses.
        await asyncio.sleep(0.05)

        remaining = self.in_flight_count
        drain_ms = round((time.monotonic() - drain_start) * 1000.0, 3)
        self.evidence.emit(
            "drain_completed",
            applied_mode=decision.mode.value,
            remaining_in_flight=remaining,
            timed_out=timed_out,
            actual_drain_ms=drain_ms,
        )

        if timed_out or remaining > 0:
            self._abort_all_connections()
            await asyncio.sleep(0)

        flush_ms, flush_err = await self.evaluator.close(timeout_seconds=2.0)

        self.evidence.emit(
            "process_exiting",
            exit_code=0,
            applied_mode=decision.mode.value,
            remaining_in_flight=remaining,
            timed_out=timed_out,
            policy_flush_duration_ms=flush_ms,
            policy_flush_error=flush_err,
        )
        self._exit_code = 0
        self._shutdown_complete_event.set()
        return decision

    async def start(self) -> tuple[str, int]:
        """Start the aiohttp TCP server; NEVER evaluates shutdown_mode at startup (A03)."""
        self._runner = web.AppRunner(
            self._app,
            handle_signals=False,
            keepalive_timeout=self.config.keepalive_timeout_seconds,
            shutdown_timeout=1.0,
        )
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.config.host, self.config.port)
        await self._site.start()

        bound_port = self.config.port
        if self._site._server and self._site._server.sockets:
            bound_port = int(self._site._server.sockets[0].getsockname()[1])

        self.evidence.emit(
            "service_started",
            host=self.config.host,
            port=bound_port,
            startup_mode_evaluated=False,
            workload_profile=self.config.workload_profile,
            traffic_label=self.config.traffic_label,
            keepalive_timeout_seconds=self.config.keepalive_timeout_seconds,
        )
        return self.config.host, bound_port

    async def cleanup(self) -> None:
        if self._runner is not None:
            try:
                await self._runner.cleanup()
            finally:
                self._runner = None
                self._site = None

    async def run_forever(self) -> int:
        """Run until SIGTERM or SIGINT completes shutdown lifecycle."""
        loop = asyncio.get_running_loop()
        sigterm_task: asyncio.Task[Any] | None = None

        def _on_signal(signum: int) -> None:
            nonlocal sigterm_task
            if sigterm_task is None:
                sigterm_task = loop.create_task(self.handle_sigterm())

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, _on_signal, sig)
            except NotImplementedError:
                pass

        await self.start()
        try:
            await self._shutdown_complete_event.wait()
            if sigterm_task is not None:
                await sigterm_task
        finally:
            await self.cleanup()
        return self._exit_code


def main() -> None:
    # C's adapter logs every decision as one `policy_decision {json}` line at INFO level.
    # Python drops INFO by default, so route it to stderr; stdout stays pure JSONL evidence.
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    config = ServiceConfig.from_env()
    controller = SampleServiceController(config)
    exit_code = asyncio.run(controller.run_forever())
    if config.exit_process_on_shutdown:
        os._exit(exit_code) if exit_code != 0 else None
    raise SystemExit(exit_code)
