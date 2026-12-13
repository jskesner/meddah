"""Priority single-flight Local LLM Queue with ~150ms coalescing & deterministic bypass."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.llm_router import LlmRequest
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="local_llm_queue",
    spec_section="1.3.1",
    label="Single-Flight Priority Local LLM Queue & 150ms Action Coalescer",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("resolve_now",),
        ui_panels=("AiThinkingIndicator",),
        schema_blocks=("QueuedLlmJob",),
    ),
    scope="campaign",
    ai_dependency="none",
)

QueueJobStatus = Literal[
    "queued",
    "coalesced",
    "running",
    "completed",
    "bypassed_deterministic",
]


class QueuedLlmJob(BaseModel):
    """Scheduled single-flight local inference job with coalescing & bypass metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    job_id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    priority: int = 1
    logical_ts_ms: int = Field(default=0, ge=0)
    seq: int = Field(default=1, ge=1)
    request: LlmRequest
    coalesced_count: int = Field(default=1, ge=1)
    status: QueueJobStatus = "queued"


class LocalLlmQueue:
    """Coordinates single-GPU inference in priority order with ~150ms action coalescing."""

    def __init__(self, *, coalesce_window_ms: int = 150) -> None:
        self._coalesce_window_ms = max(0, coalesce_window_ms)
        self._seq = 0
        self._jobs: dict[str, QueuedLlmJob] = {}
        self._in_flight_job_id: str | None = None

    @property
    def in_flight_job_id(self) -> str | None:
        """Return currently running job_id under single-flight lock, if any."""
        return self._in_flight_job_id

    def pending_jobs(self) -> tuple[QueuedLlmJob, ...]:
        """Return pending queued jobs sorted by priority ascending, logical_ts_ms, seq."""
        pending = [j for j in self._jobs.values() if j.status == "queued"]
        pending.sort(key=lambda j: (j.priority, j.logical_ts_ms, j.seq))
        return tuple(pending)

    def get_job(self, job_id: str) -> QueuedLlmJob:
        """Return tracked job record by ID."""
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"Unknown queued LLM job '{job_id}'")
        return job

    def enqueue(
        self,
        scene_id: str,
        request: LlmRequest,
        *,
        priority: int = 1,
        logical_ts_ms: int = 0,
    ) -> QueuedLlmJob:
        """Enqueue a request, coalescing near-simultaneous same-scene pending prompts."""
        # Coalesce if an unstarted queued job exists in same scene within coalesce_window_ms
        for cand in self.pending_jobs():
            if (
                cand.scene_id == scene_id
                and cand.request.task_id == request.task_id
                and abs(logical_ts_ms - cand.logical_ts_ms) <= self._coalesce_window_ms
            ):
                merged_prompt = (
                    f"{cand.request.prompt_text}\n\n[Coalesced Action]\n{request.prompt_text}"
                )
                merged_req = cand.request.model_copy(update={"prompt_text": merged_prompt})
                updated = cand.model_copy(
                    update={
                        "request": merged_req,
                        "priority": min(cand.priority, priority),
                        "coalesced_count": cand.coalesced_count + 1,
                    }
                )
                self._jobs[cand.job_id] = updated
                return updated

        self._seq += 1
        jid = f"llmjob_{self._seq:06d}"
        job = QueuedLlmJob(
            job_id=jid,
            scene_id=scene_id,
            priority=priority,
            logical_ts_ms=logical_ts_ms,
            seq=self._seq,
            request=request,
        )
        self._jobs[jid] = job
        return job

    def acquire_next(self) -> QueuedLlmJob | None:
        """Acquire highest-priority pending job when single-flight lock is free."""
        if self._in_flight_job_id is not None:
            return None
        pending = self.pending_jobs()
        if not pending:
            return None
        top = pending[0]
        running = top.model_copy(update={"status": "running"})
        self._jobs[top.job_id] = running
        self._in_flight_job_id = top.job_id
        return running

    def complete_in_flight(self, job_id: str) -> QueuedLlmJob:
        """Mark running job complete and release single-flight lock."""
        job = self.get_job(job_id)
        done = job.model_copy(update={"status": "completed"})
        self._jobs[job_id] = done
        if self._in_flight_job_id == job_id:
            self._in_flight_job_id = None
        return done

    def resolve_deterministically_now(self, job_id: str) -> QueuedLlmJob:
        """Bypass waiting LLM inference immediately in favor of the deterministic engine."""
        job = self.get_job(job_id)
        bypassed = job.model_copy(update={"status": "bypassed_deterministic"})
        self._jobs[job_id] = bypassed
        if self._in_flight_job_id == job_id:
            self._in_flight_job_id = None
        return bypassed
