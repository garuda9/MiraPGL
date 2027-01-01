import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .interpreter import Interpreter
from .id_mint import mint_permanent_id
from .lexer import LexerError
from .parser import ParseError
from .runtime import BudgetContext, BudgetError, MiraPGLError
from .safety import StaticSafetyChecker


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_write_text(path: str, text: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _atomic_write_json(path: str, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2))


def _mint_scoped_id(ledger_path: str, category: str, name: str) -> str:
    """Append-only 256-bit ID ledger scoped to a custom EnvironmentManager root_dir."""
    canonical_key = f"{category}::{name}"
    existing: Dict[str, Dict[str, str]] = {}
    if os.path.exists(ledger_path):
        with open(ledger_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    existing[rec["key"]] = rec
                except Exception:
                    pass
    if canonical_key in existing:
        return existing[canonical_key]["id"]

    used_ids = {rec["id"] for rec in existing.values()}
    nonce = 0
    while True:
        material = f"MIRAPGL-PERM-V1|{canonical_key}|{nonce}".encode("utf-8")
        digest = hashlib.sha256(material).hexdigest()
        perm_id = f"PYR-ID-{digest}"
        if perm_id not in used_ids:
            break
        nonce += 1

    rec = {
        "id": perm_id,
        "key": canonical_key,
        "category": category,
        "name": name,
        "bits": 256,
        "minted_at": _utc_now(),
    }
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return perm_id


@dataclass
class SandboxReport:
    passed: bool
    steps_budget: int
    energy_budget_j: Optional[float]
    elapsed_ms: float
    output: List[str] = field(default_factory=list)
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    mission_log: List[str] = field(default_factory=list)
    dropped_bundles: int = 0


@dataclass
class TransportBundle:
    bundle_id: str
    version: int
    author: str
    notes: str
    sha256: str
    status: str  # PENDING | PROMOTED | REJECTED
    created_at: str
    promoted_at: Optional[str] = None
    source_name: str = "candidate.mj"
    source_code: str = ""
    sandbox_report: Dict[str, Any] = field(default_factory=dict)
    permanent_id: str = ""  # Permanent 256-bit traceable Transport Gate ID


class SandboxRunner:
    """Isolated execution environment for testing untrusted / AI-generated MiraPGL code."""

    def __init__(self, default_steps: int = 10_000, default_energy_j: Optional[float] = None):
        self.default_steps = default_steps
        self.default_energy_j = default_energy_j

    def run(
        self,
        source: str,
        steps: Optional[int] = None,
        energy_j: Optional[float] = None,
    ) -> SandboxReport:
        step_limit = steps if steps is not None else self.default_steps
        energy_limit = energy_j if energy_j is not None else self.default_energy_j
        output: List[str] = []
        interp = Interpreter(output_fn=output.append, sandbox_mode=True)
        # Enforce hard resource envelope on the entire sandbox run
        interp.budget_stack.append(
            BudgetContext(energy_remaining=energy_limit, steps_remaining=step_limit)
        )
        t0 = time.perf_counter()
        try:
            interp.run_source(source)
            elapsed = (time.perf_counter() - t0) * 1000.0
            return SandboxReport(
                passed=True,
                steps_budget=step_limit,
                energy_budget_j=energy_limit,
                elapsed_ms=round(elapsed, 3),
                output=output,
                mission_log=list(interp.mission_log),
                dropped_bundles=interp.dtn.dropped_expired,
            )
        except (MiraPGLError, LexerError, ParseError, BudgetError) as err:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return SandboxReport(
                passed=False,
                steps_budget=step_limit,
                energy_budget_j=energy_limit,
                elapsed_ms=round(elapsed, 3),
                output=output,
                error_type=type(err).__name__,
                error_message=str(err),
                mission_log=list(interp.mission_log),
                dropped_bundles=interp.dtn.dropped_expired,
            )
        finally:
            interp.budget_stack.clear()


class EnvironmentManager:
    """
    Dual-environment manager with a verified Transport Gate:
        [Sandbox]  --->  [Transport Gate (SHA-256 + Checks)]  --->  [Live]
    Designed for continuous background improvement by developers and AI bots.
    """

    def __init__(self, root_dir: str = ".mirapgl_env", sandbox: Optional[SandboxRunner] = None):
        self.root_dir = os.path.abspath(root_dir)
        self.sandbox = sandbox or SandboxRunner()
        self._lock = threading.RLock()

        self.sandbox_inbox = os.path.join(self.root_dir, "sandbox", "inbox")
        self.sandbox_rejected = os.path.join(self.root_dir, "sandbox", "rejected")
        self.transport_queue = os.path.join(self.root_dir, "transport", "queue")
        self.transport_archive = os.path.join(self.root_dir, "transport", "archive")
        self.live_dir = os.path.join(self.root_dir, "live")
        self.live_history = os.path.join(self.live_dir, "history")
        self.live_current = os.path.join(self.live_dir, "current.mj")
        self.live_meta = os.path.join(self.live_dir, "meta.json")
        self.audit_log = os.path.join(self.root_dir, "audit.jsonl")

        for path in (
            self.sandbox_inbox,
            self.sandbox_rejected,
            self.transport_queue,
            self.transport_archive,
            self.live_history,
        ):
            os.makedirs(path, exist_ok=True)

    # ---- Ledger scoping ----

    def _mint_bundle_id(self, category: str, name: str) -> str:
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        default_env_root = os.path.abspath(os.path.join(repo_root, ".mirapgl_env"))
        if os.path.normcase(self.root_dir) == os.path.normcase(default_env_root):
            return mint_permanent_id(repo_root, category, name)
        scoped_ledger = os.path.join(self.root_dir, "id_ledger.jsonl")
        return _mint_scoped_id(scoped_ledger, category, name)

    # ---- Audit logging ----

    def _log(self, event: str, details: Dict[str, Any]):
        entry = {"ts": _utc_now(), "event": event, **details}
        with open(self.audit_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def _history_numbers(self) -> List[int]:
        nums: List[int] = []
        if not os.path.isdir(self.live_history):
            return nums
        for name in os.listdir(self.live_history):
            if name.startswith("v") and name.endswith(".mj"):
                try:
                    nums.append(int(os.path.splitext(name)[0][1:]))
                except ValueError:
                    pass
        return nums

    def _next_version(self) -> int:
        meta = self.live_status()
        current_v = meta.get("version", 0) if meta else 0
        existing = []
        for folder in (self.transport_queue, self.transport_archive):
            for name in os.listdir(folder):
                if name.endswith(".json"):
                    try:
                        with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
                            existing.append(int(json.load(f).get("version", 0)))
                    except Exception:
                        pass
        for name in os.listdir(self.live_history):
            if name.endswith(".meta.json"):
                try:
                    with open(os.path.join(self.live_history, name), "r", encoding="utf-8") as f:
                        existing.append(int(json.load(f).get("version", 0)))
                except Exception:
                    pass
        return max([current_v] + existing) + 1

    # ---- Stage 1: Sandbox -> Transport ----

    def submit_candidate(
        self,
        source: str,
        source_name: str = "candidate.mj",
        author: str = "developer",
        notes: str = "",
        steps: Optional[int] = None,
        check_opts: Optional[Dict[str, Any]] = None,
    ) -> TransportBundle:
        """STRICT GATE: Run StaticSafetyChecker AND bounded Sandbox; queue only if BOTH pass."""
        opts = dict(check_opts or {})
        opts.setdefault("sandbox_mode", True)
        step_budget = steps if steps is not None else self.sandbox.default_steps

        safety_passed = False
        safety_issues: List[str] = []
        ram_avail: Optional[float] = None
        ram_req = 24.0

        try:
            safety_rep = StaticSafetyChecker(**opts).check_source(source)
            safety_passed = safety_rep.passed
            safety_issues = [str(i) for i in safety_rep.issues]
            ram_avail = safety_rep.ram_available_mb
            ram_req = safety_rep.ram_required_mb
            safety_err_type = "StaticSafetyError"
            safety_err_msg = "; ".join(safety_issues)
        except (LexerError, ParseError, MiraPGLError) as err:
            safety_passed = False
            safety_issues = [str(err)]
            safety_err_type = type(err).__name__
            safety_err_msg = str(err)
        except Exception as exc:
            safety_passed = False
            safety_issues = [str(exc)]
            safety_err_type = type(exc).__name__
            safety_err_msg = str(exc)

        if not safety_passed:
            report = SandboxReport(
                passed=False,
                steps_budget=step_budget,
                energy_budget_j=self.sandbox.default_energy_j,
                elapsed_ms=0.0,
                error_type=safety_err_type,
                error_message=safety_err_msg,
            )
            passed_all = False
        else:
            report = self.sandbox.run(source, steps=steps)
            passed_all = report.passed

        with self._lock:
            version = self._next_version()
            digest = _sha256(source)
            bundle_id = f"mirapgl-v{version}-{digest[:8]}"
            status = "PENDING" if passed_all else "REJECTED"

            rep_dict = asdict(report)
            rep_dict["safety_passed"] = safety_passed
            rep_dict["safety_issues"] = safety_issues
            rep_dict["ram_available_mb"] = ram_avail
            rep_dict["ram_required_mb"] = ram_req

            perm_id = self._mint_bundle_id("transport_bundle", f"{bundle_id}::{digest[:16]}")

            bundle = TransportBundle(
                bundle_id=bundle_id,
                version=version,
                author=author,
                notes=notes,
                sha256=digest,
                status=status,
                created_at=_utc_now(),
                source_name=source_name,
                source_code=source,
                sandbox_report=rep_dict,
                permanent_id=perm_id,
            )

            target_dir = self.transport_queue if passed_all else self.sandbox_rejected
            bundle_path = os.path.join(target_dir, f"{bundle_id}.json")
            _atomic_write_json(bundle_path, asdict(bundle))

            self._log(
                "SANDBOX_PASS" if passed_all else "SANDBOX_REJECT",
                {
                    "bundle_id": bundle_id,
                    "permanent_id": perm_id,
                    "author": author,
                    "source_name": source_name,
                    "sha256": digest,
                    "error": report.error_message,
                },
            )
            return bundle

    # ---- Stage 2: Transport Queue -> Live ----

    def list_bundles(self, include_archive: bool = True) -> List[TransportBundle]:
        with self._lock:
            bundles: List[TransportBundle] = []
            folders = [self.transport_queue]
            if include_archive:
                folders.append(self.transport_archive)
            for folder in folders:
                for name in sorted(os.listdir(folder)):
                    if name.endswith(".json"):
                        with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
                            bundles.append(TransportBundle(**json.load(f)))
            return bundles

    def _find_queued_path(self, bundle_id: Optional[str] = None) -> str:
        def _bundle_sort_key(fname: str):
            m = re.search(r"-v(\d+)(?:-|\.json)", fname)
            return (int(m.group(1)) if m else -1, fname)
        queued = sorted(
            (f for f in os.listdir(self.transport_queue) if f.endswith(".json")),
            key=_bundle_sort_key,
        )
        if not queued:
            raise MiraPGLError("Transport queue is empty — no verified bundles awaiting promotion")
        if bundle_id is None:
            return os.path.join(self.transport_queue, queued[-1])
        target = os.path.join(self.transport_queue, f"{bundle_id}.json")
        if not os.path.exists(target):
            raise MiraPGLError(f"Bundle '{bundle_id}' not found in transport queue")
        return target

    def promote(self, bundle_id: Optional[str] = None) -> TransportBundle:
        """
        Verify bundle integrity (SHA-256 + passing sandbox report),
        snapshot current Live for rollback, and atomically swap Live.
        """
        with self._lock:
            qpath = self._find_queued_path(bundle_id)
            with open(qpath, "r", encoding="utf-8") as f:
                bundle = TransportBundle(**json.load(f))

            # Gate 1: Must have passed BOTH static check AND bounded Sandbox
            if (
                not bundle.sandbox_report.get("passed", False)
                or not bundle.sandbox_report.get("safety_passed", False)
                or bundle.status != "PENDING"
            ):
                raise MiraPGLError(
                    f"Transport gate blocked '{bundle.bundle_id}': must pass BOTH static check and Sandbox run"
                )

            # Gate 2: Checksum integrity (tamper protection)
            actual_sha = _sha256(bundle.source_code)
            if actual_sha != bundle.sha256:
                self._log(
                    "TRANSPORT_TAMPER_BLOCKED",
                    {"bundle_id": bundle.bundle_id, "expected": bundle.sha256, "actual": actual_sha},
                )
                raise MiraPGLError(
                    f"Transport gate integrity failure for '{bundle.bundle_id}': SHA-256 mismatch"
                )

            # Gate 3: Archive current Live release under monotonic non-colliding history ID
            prev_meta = self.live_status()
            if os.path.exists(self.live_current) and prev_meta:
                hist_nums = self._history_numbers()
                hist_seq = max([0] + hist_nums) + 1
                hist_code = os.path.join(self.live_history, f"v{hist_seq}.mj")
                hist_meta = os.path.join(self.live_history, f"v{hist_seq}.meta.json")
                with open(self.live_current, "r", encoding="utf-8") as src:
                    _atomic_write_text(hist_code, src.read())
                _atomic_write_json(hist_meta, prev_meta)

            # Atomic write to Live
            _atomic_write_text(self.live_current, bundle.source_code)

            bundle.status = "PROMOTED"
            bundle.promoted_at = _utc_now()
            meta = {
                "bundle_id": bundle.bundle_id,
                "version": bundle.version,
                "author": bundle.author,
                "notes": bundle.notes,
                "sha256": bundle.sha256,
                "source_name": bundle.source_name,
                "promoted_at": bundle.promoted_at,
            }
            _atomic_write_json(self.live_meta, meta)

            # Move bundle from queue -> archive atomically
            archive_path = os.path.join(self.transport_archive, f"{bundle.bundle_id}.json")
            _atomic_write_json(archive_path, asdict(bundle))
            os.remove(qpath)

            self._log("LIVE_PROMOTED", {"bundle_id": bundle.bundle_id, "version": bundle.version, "author": bundle.author})
            return bundle

    # ---- Live Operations & Instant Rollback ----

    def live_status(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not os.path.exists(self.live_meta):
                return None
            with open(self.live_meta, "r", encoding="utf-8") as f:
                meta = json.load(f)
            history_files = [n for n in os.listdir(self.live_history) if n.endswith(".mj")]
            meta["history_count"] = len(history_files)
            return meta

    def run_live(self, output_fn: Optional[Callable[[str], None]] = None, *, sandbox_mode: bool = True) -> List[str]:
        with self._lock:
            if not os.path.exists(self.live_current):
                raise MiraPGLError("No active Live program deployed yet — promote a bundle first")
            with open(self.live_current, "r", encoding="utf-8") as f:
                source = f.read()
            meta = self.live_status() or {}
            if meta.get("sha256") and _sha256(source) != meta["sha256"]:
                raise MiraPGLError("Live integrity check failed: current.mj SHA-256 does not match meta.json")

        captured: List[str] = []
        sink = output_fn or captured.append
        interp = Interpreter(output_fn=sink, sandbox_mode=sandbox_mode)
        interp.run_source(source)
        with self._lock:
            self._log("LIVE_RUN_OK", {"version": meta.get("version"), "bundle_id": meta.get("bundle_id")})
        return captured

    def rollback(self) -> Dict[str, Any]:
        with self._lock:
            versions = self._history_numbers()
            if not versions:
                raise MiraPGLError("No previous Live version available for rollback")
            prev_seq = max(versions)
            hist_code = os.path.join(self.live_history, f"v{prev_seq}.mj")
            hist_meta = os.path.join(self.live_history, f"v{prev_seq}.meta.json")

            with open(hist_code, "r", encoding="utf-8") as src:
                _atomic_write_text(self.live_current, src.read())
            with open(hist_meta, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            _atomic_write_json(self.live_meta, meta)

            os.remove(hist_code)
            os.remove(hist_meta)
            self._log(
                "LIVE_ROLLBACK",
                {"restored_version": meta.get("version", prev_seq), "history_seq": prev_seq, "bundle_id": meta.get("bundle_id")},
            )
            return meta

    # ---- Background AI-Bot / Developer Inbox Watcher ----

    def process_inbox_once(self, auto_promote: bool = True, author: str = "ai-bot") -> List[TransportBundle]:
        """Scan sandbox/inbox/ for .mj files, test them, queue passing ones, and optionally promote."""
        processed: List[TransportBundle] = []
        for name in sorted(os.listdir(self.sandbox_inbox)):
            if not name.endswith(".mj"):
                continue
            fpath = os.path.join(self.sandbox_inbox, name)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    source = f.read()
            except (UnicodeDecodeError, OSError) as exc:
                try:
                    os.remove(fpath)
                except OSError:
                    pass
                with self._lock:
                    version = self._next_version()
                    digest = _sha256(f"{name}:{exc}")
                    bundle_id = f"mirapgl-v{version}-{digest[:8]}"
                    perm_id = self._mint_bundle_id("transport_bundle", f"{bundle_id}::{digest[:16]}")
                    bundle = TransportBundle(
                        bundle_id=bundle_id,
                        version=version,
                        author=author,
                        notes="Rejected unreadable/malformed inbox file",
                        sha256=digest,
                        status="REJECTED",
                        created_at=_utc_now(),
                        source_name=name,
                        source_code="",
                        sandbox_report={
                            "passed": False,
                            "safety_passed": False,
                            "error_type": type(exc).__name__,
                            "error_message": f"Failed to read '{name}': {exc}",
                        },
                        permanent_id=perm_id,
                    )
                    _atomic_write_json(os.path.join(self.sandbox_rejected, f"{bundle_id}.json"), asdict(bundle))
                    self._log(
                        "SANDBOX_REJECT",
                        {
                            "bundle_id": bundle_id,
                            "permanent_id": perm_id,
                            "author": author,
                            "source_name": name,
                            "sha256": digest,
                            "error": str(exc),
                        },
                    )
                processed.append(bundle)
                continue

            try:
                os.remove(fpath)
            except OSError:
                pass

            bundle = self.submit_candidate(
                source=source,
                source_name=name,
                author=author,
                notes="Processed from background sandbox inbox",
            )
            if bundle.status == "PENDING" and auto_promote:
                bundle = self.promote(bundle.bundle_id)
            processed.append(bundle)
        return processed
