# Workorder: IPOs, Capital Raises (FPO/QIP/OFS) & Bounded Agentic Tool Loop

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Extends:** `V6.1` (`actions.py`), `V7` (`provider.py`), and `V8.3` (`research_dag.py` / `graph.py`)
- **Do NOT touch `mx-agent/`.**

---

## 1. IPOs & Capital Raises (`ipo`, `fpo`, `qip`, `ofs`, `preferential`, `warrant`)

Currently `backend/app/actions.py` only extracts `dividend`, `buyback`, `bonus`, `split`, `demerger`, `rights`. Extend it cleanly:

1. **`backend/app/actions.py`:**
   - Expand `ACTION_TYPES` to include `"ipo"`, `"fpo"`, `"qip"`, `"ofs"`, `"preferential"`, `"warrant"`.
   - Update `extract_corporate_action(headline: str)`:
     - Match `"ipo"`, `"drhp"`, `"rhp"`, `"initial public offer"` → `"ipo"`
     - Match `"fpo"`, `"follow-on public offer"`, `"further public offer"` → `"fpo"`
     - Match `"qip"`, `"qualified institutional placement"` → `"qip"`
     - Match `"ofs"`, `"offer for sale"` → `"ofs"`
     - Match `"preferential issue"`, `"preferential allotment"` → `"preferential"`
     - Match `"convertible warrant"`, `"share warrant"`, `"warrants"` → `"warrant"`
   - Also extract capital-raise / IPO rows from **SEBI / RSS `Article` headlines** (not just `ExchangeFiling`) when `article.source.category == "regulator"` or `article.tag.event_type == "corporate_action"`, storing into `CorporateAction` (`filing_id=None`, `source_url=article.url`, deduplicated by `headline + source_url`).
2. **`frontend/app/actions/page.tsx`:**
   - Add filter pills for `IPO`, `QIP`, `FPO`, `OFS`, `Preferential` in `ACTION_TYPES`.
3. **Tests (`backend/tests/test_actions.py`):**
   - Test extraction of `ipo`, `fpo`, `qip`, `ofs`, `preferential`, and `warrant` headlines + deduplication.

---

## 2. Bounded Agentic Tool-Calling Loop for Groq / OpenAI-Compatible Providers

Every L1 agent already has its own dedicated `*_SYSTEM_PROMPT`. To give Groq (`llama-3.3-70b-versatile`) true multi-step **agentic** reasoning grounded in your local database:

1. **`backend/app/ai/provider.py`:**
   - Add `ToolDef` / `complete_with_tools(self, system: str, user: str, tools: list[dict[str, Any]], tool_executor: Callable[[str, dict[str, Any]], str], max_steps: int = 4) -> str`:
     - In `OpenAICompatibleProvider`: sends `tools` in `/chat/completions`, executes returned `tool_calls` via `tool_executor(name, args_dict)` in a bounded loop (`<= max_steps`), appends `{"role": "tool", ...}` messages, and returns the final assistant content.
     - In `FakeProvider`: supports deterministic scripted tool-call sequences or direct canned JSON so all unit tests run 100% offline.
2. **`backend/app/ai/agentic_analyst.py` (new):**
   - Dedicated `AGENTIC_ANALYST_SYSTEM_PROMPT` instructing the model to verify companies, recent filings, and macro regime via tools before answering (SEBI-compliant, informational only, never invent tickers).
   - Expose 4 **read-only grounded tools** backed by SQLAlchemy `Session`:
     - `search_instruments(query: str)` → calls `resolve_company()` / prefix match on `instruments`
     - `search_filings(symbol_or_keyword: str)` → recent `ExchangeFiling` rows
     - `get_company_facts(symbol: str)` → `CompanyFact` segment/capacity rows
     - `get_recent_signals(theme: str)` → recent `DemandSignal` / `PolicySignal` rows
   - `run_agentic_theme_brief(session, provider, theme: str) -> dict[str, Any]` runs `complete_with_tools(..., max_steps=4)` and validates the final JSON output (degrading safely on malformed output and logging to `AgentRun` / `LlmDeadLetter`).
3. **Tests (`backend/tests/test_agentic_analyst.py`):**
   - Test multi-step tool loop with `FakeProvider` + `httpx.MockTransport` (simulating a tool-call turn followed by a final JSON turn) and verify `max_steps` cap prevents infinite loops.
4. **Verification & Commit:**
   - Run all backend (`ruff check .`, `ruff format --check .`, `mypy app`, `pytest -q`) and frontend (`npm run lint`, `npx next typegen`, `npx tsc --noEmit`, `npm run build`) checks, then commit cleanly.
