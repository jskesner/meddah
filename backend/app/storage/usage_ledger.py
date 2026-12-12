"""Separate SQLite Cloud/Local Provider Usage Ledger & Budget Cost Controls."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.storage.event_store import open_campaign_sqlite, utc_now_iso
from app.storage.models import (
    BudgetCheckResult,
    BudgetConfig,
    PriceTableEntry,
    ProviderCategory,
    UsageLedgerEntry,
    UsageSummary,
)

DEFAULT_PRICE_ENTRIES: tuple[PriceTableEntry, ...] = (
    PriceTableEntry(
        provider="ollama",
        model="default-local",
        category="llm",
        is_local=True,
        notes="Local runtime inference incurs $0.00 API cost.",
    ),
    PriceTableEntry(
        provider="piper",
        model="piper-local",
        category="tts",
        is_local=True,
        notes="Local TTS incurs $0.00 API cost.",
    ),
    PriceTableEntry(
        provider="openai",
        model="gpt-4o-mini",
        category="llm",
        input_usd_per_1m_tokens=0.15,
        output_usd_per_1m_tokens=0.60,
        cached_usd_per_1m_tokens=0.075,
    ),
    PriceTableEntry(
        provider="anthropic",
        model="claude-3-5-haiku",
        category="llm",
        input_usd_per_1m_tokens=0.80,
        output_usd_per_1m_tokens=4.00,
        cached_usd_per_1m_tokens=0.08,
    ),
    PriceTableEntry(
        provider="gemini",
        model="gemini-2.5-flash",
        category="llm",
        input_usd_per_1m_tokens=0.15,
        output_usd_per_1m_tokens=0.60,
        cached_usd_per_1m_tokens=0.0375,
    ),
    PriceTableEntry(
        provider="openai",
        model="gpt-image-1",
        category="image",
        per_image_usd=0.04,
    ),
    PriceTableEntry(
        provider="openai",
        model="tts-1",
        category="tts",
        usd_per_1k_chars=0.015,
    ),
)


def estimate_tokens(text: str) -> int:
    """Deterministic fallback token estimator (~4 chars/token) when counts are omitted."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


class UsageLedgerStore:
    """Maintains provider call telemetry & cost budgets separate from replay events."""

    def __init__(self, campaign_dir: Path, campaign_id: str = "campaign") -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.campaign_id = campaign_id
        self.db_path = self.campaign_dir / "campaign.sqlite"
        self._ensure_schema()

    @contextmanager
    def _transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = open_campaign_sqlite(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._transaction(immediate=True) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS price_table (
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    category TEXT NOT NULL,
                    entry_json TEXT NOT NULL,
                    PRIMARY KEY (provider, model, category)
                );

                CREATE TABLE IF NOT EXISTS usage_ledger (
                    entry_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    category TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    day_iso TEXT NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    entry_json TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );
                """
            )
            cnt = conn.execute("SELECT COUNT(*) AS cnt FROM price_table").fetchone()
            if cnt is not None and int(cnt["cnt"]) == 0:
                for entry in DEFAULT_PRICE_ENTRIES:
                    conn.execute(
                        "INSERT INTO price_table (provider, model, category, entry_json) "
                        "VALUES (?, ?, ?, ?)",
                        (entry.provider, entry.model, entry.category, entry.model_dump_json()),
                    )

    def set_price_entry(self, entry: PriceTableEntry) -> PriceTableEntry:
        """Insert or update a user-editable price rate in SQLite."""
        with self._transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO price_table (provider, model, category, entry_json) "
                "VALUES (?, ?, ?, ?)",
                (entry.provider, entry.model, entry.category, entry.model_dump_json()),
            )
        return entry

    def list_price_table(self) -> list[PriceTableEntry]:
        """Return configured provider/model rates ordered alphabetically."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT entry_json FROM price_table ORDER BY provider, model, category"
            ).fetchall()
        return [PriceTableEntry.model_validate_json(str(r["entry_json"])) for r in rows]

    def _resolve_price_entry(
        self,
        conn: sqlite3.Connection,
        provider: str,
        model: str,
        category: ProviderCategory,
    ) -> PriceTableEntry | None:
        row = conn.execute(
            "SELECT entry_json FROM price_table WHERE provider = ? AND model = ? AND category = ?",
            (provider, model, category),
        ).fetchone()
        if row is not None:
            return PriceTableEntry.model_validate_json(str(row["entry_json"]))
        fallback = conn.execute(
            "SELECT entry_json FROM price_table WHERE provider = ? AND category = ? LIMIT 1",
            (provider, category),
        ).fetchone()
        if fallback is not None:
            return PriceTableEntry.model_validate_json(str(fallback["entry_json"]))
        return None

    def record_call(
        self,
        *,
        provider: str,
        model: str,
        category: ProviderCategory,
        task_id: str,
        session_id: str = "default",
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        cached_tokens: int = 0,
        prompt_text: str = "",
        completion_text: str = "",
        images_count: int = 0,
        tts_chars: int = 0,
        latency_ms: int = 0,
        is_local: bool | None = None,
        day_iso: str | None = None,
        timestamp_iso: str | None = None,
    ) -> UsageLedgerEntry:
        """Record one AI/media call with provider token counts or deterministic estimate."""
        eff_day = day_iso or "2026-01-01"
        token_source = (
            "provider"
            if (prompt_tokens is not None and completion_tokens is not None)
            else "estimated"
        )
        eff_prompt = prompt_tokens if prompt_tokens is not None else estimate_tokens(prompt_text)
        eff_comp = (
            completion_tokens if completion_tokens is not None else estimate_tokens(completion_text)
        )

        with self._transaction(immediate=True) as conn:
            cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM usage_ledger").fetchone()
            seq_idx = (int(cnt_row["cnt"]) + 1) if cnt_row is not None else 1
            eff_created = utc_now_iso(timestamp_iso, seq=seq_idx)
            rate = self._resolve_price_entry(conn, provider, model, category)
            local_flag = (
                is_local
                if is_local is not None
                else (rate.is_local if rate is not None else provider in {"ollama", "piper"})
            )
            cost_usd = 0.0
            if not local_flag and rate is not None:
                billable_prompt = max(0, eff_prompt - cached_tokens)
                cost_usd = (
                    (billable_prompt / 1_000_000.0) * rate.input_usd_per_1m_tokens
                    + (eff_comp / 1_000_000.0) * rate.output_usd_per_1m_tokens
                    + (cached_tokens / 1_000_000.0) * rate.cached_usd_per_1m_tokens
                    + images_count * rate.per_image_usd
                    + (tts_chars / 1000.0) * rate.usd_per_1k_chars
                )

            entry = UsageLedgerEntry(
                entry_id=f"usg_{seq_idx:08d}",
                campaign_id=self.campaign_id,
                session_id=session_id,
                provider=provider,
                model=model,
                category=category,
                task_id=task_id,
                prompt_tokens=eff_prompt,
                completion_tokens=eff_comp,
                cached_tokens=cached_tokens,
                images_count=images_count,
                tts_chars=tts_chars,
                latency_ms=latency_ms,
                estimated_cost_usd=round(cost_usd, 6),
                token_source=token_source,
                day_iso=eff_day,
                created_at_iso=eff_created,
            )
            conn.execute(
                """
                INSERT INTO usage_ledger (
                    entry_id, campaign_id, session_id, provider, model, category,
                    task_id, day_iso, estimated_cost_usd, entry_json, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.entry_id,
                    entry.campaign_id,
                    entry.session_id,
                    entry.provider,
                    entry.model,
                    entry.category,
                    entry.task_id,
                    entry.day_iso,
                    entry.estimated_cost_usd,
                    entry.model_dump_json(),
                    entry.created_at_iso,
                ),
            )
            return entry

    def check_budget(
        self,
        budget: BudgetConfig,
        *,
        category: ProviderCategory,
        estimated_call_cost_usd: float = 0.0,
        session_id: str | None = None,
        day_iso: str | None = None,
    ) -> BudgetCheckResult:
        """Evaluate 80% warnings, 100% overrun policy & high-cost pre-call confirmations."""
        eff_day = day_iso or "2026-01-01"
        with self._transaction(immediate=False) as conn:
            camp_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS s FROM usage_ledger"
            ).fetchone()
            camp_spend = float(camp_row["s"]) if camp_row is not None else 0.0

            sess_spend = 0.0
            if session_id is not None:
                srow = conn.execute(
                    "SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS s "
                    "FROM usage_ledger WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                sess_spend = float(srow["s"]) if srow is not None else 0.0

            drow = conn.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS s "
                "FROM usage_ledger WHERE day_iso = ?",
                (eff_day,),
            ).fetchone()
            day_spend = float(drow["s"]) if drow is not None else 0.0

            crow = conn.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS s "
                "FROM usage_ledger WHERE category = ?",
                (category,),
            ).fetchone()
            cat_spend = float(crow["s"]) if crow is not None else 0.0

        warning_80 = False
        exceeded_100 = False
        reasons: list[str] = []

        checks: list[tuple[str, float, float | None]] = [
            ("campaign", camp_spend, budget.campaign_cap_usd),
            ("daily", day_spend, budget.daily_cap_usd),
            (f"category:{category}", cat_spend, budget.category_caps_usd.get(category)),
        ]
        if session_id is not None:
            checks.append(("session", sess_spend, budget.session_cap_usd))

        for scope, spent, cap in checks:
            if cap is None or cap <= 0:
                continue
            projected = spent + estimated_call_cost_usd
            ratio = round(projected / cap, 9)
            if ratio >= 1.0:
                exceeded_100 = True
                reasons.append(f"{scope} budget exceeded ({projected:.4f}/{cap:.4f} USD)")
            elif ratio >= 0.8:
                warning_80 = True
                reasons.append(f"{scope} budget >=80% ({projected:.4f}/{cap:.4f} USD)")

        requires_conf = (
            budget.confirm_threshold_usd > 0
            and estimated_call_cost_usd >= budget.confirm_threshold_usd
        )
        if requires_conf:
            reasons.append(
                f"Estimated call cost ({estimated_call_cost_usd:.4f} USD) meets confirm threshold."
            )

        allowed = True
        if (exceeded_100 and budget.overrun_policy in {"pause_and_fallback", "ask_each_time"}) or (
            requires_conf and budget.overrun_policy == "ask_each_time"
        ):
            allowed = False

        return BudgetCheckResult(
            allowed=allowed,
            warning_80_pct=warning_80,
            exceeded_100_pct=exceeded_100,
            requires_confirmation=requires_conf,
            overrun_policy=budget.overrun_policy,
            reasons=tuple(reasons),
            current_spend_usd=round(camp_spend, 6),
        )

    def summarize(self, *, session_id: str | None = None) -> UsageSummary:
        """Aggregate token, cost, provider, category & task breakdowns."""
        with self._transaction(immediate=False) as conn:
            if session_id is not None:
                rows = conn.execute(
                    "SELECT entry_json FROM usage_ledger WHERE session_id = ? ORDER BY rowid ASC",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT entry_json FROM usage_ledger ORDER BY rowid ASC"
                ).fetchall()

        prompt_sum = 0
        comp_sum = 0
        cached_sum = 0
        cost_sum = 0.0
        by_prov: dict[str, float] = {}
        by_task: dict[str, float] = {}
        by_cat: dict[str, float] = {}

        for r in rows:
            entry = UsageLedgerEntry.model_validate_json(str(r["entry_json"]))
            prompt_sum += entry.prompt_tokens
            comp_sum += entry.completion_tokens
            cached_sum += entry.cached_tokens
            cost_sum += entry.estimated_cost_usd
            by_prov[entry.provider] = round(
                by_prov.get(entry.provider, 0.0) + entry.estimated_cost_usd, 6
            )
            by_task[entry.task_id] = round(
                by_task.get(entry.task_id, 0.0) + entry.estimated_cost_usd, 6
            )
            by_cat[entry.category] = round(
                by_cat.get(entry.category, 0.0) + entry.estimated_cost_usd, 6
            )

        return UsageSummary(
            total_calls=len(rows),
            total_prompt_tokens=prompt_sum,
            total_completion_tokens=comp_sum,
            total_cached_tokens=cached_sum,
            total_cost_usd=round(cost_sum, 6),
            by_provider=by_prov,
            by_task=by_task,
            by_category=by_cat,
        )
