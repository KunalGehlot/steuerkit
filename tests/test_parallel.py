import threading
import time
from concurrent.futures import ThreadPoolExecutor

from fakes import FakeStructuredLLM
from test_ingest_review import blank_pdf, doc_handler, setup, stmt_handler

from steuerkit.ingest.cache import Cache
from steuerkit.ingest.parallel import parallel_map
from steuerkit.ingest.pipeline import run_ingest
from steuerkit.llm import Usage


class SlowLLM(FakeStructuredLLM):
    """Sleeps in every call and records how many calls overlapped."""

    def __init__(self) -> None:
        super().__init__({"record_document_facts": self._doc, "record_candidates": stmt_handler})
        self.active = 0
        self.peak = 0
        self._guard = threading.Lock()

    def _doc(self, content):
        with self._guard:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.05)
        with self._guard:
            self.active -= 1
        return doc_handler(content)


def _many_docs(tmp_path, n=6):
    cfg = setup(tmp_path)
    for i in range(n):
        blank_pdf(tmp_path / f"input/2025/documents/monitor_{i}.pdf")
    # a byte-identical copy of an existing file
    (tmp_path / "input/2025/documents/zz_copy.pdf").write_bytes(
        (tmp_path / "input/2025/documents/monitor_0.pdf").read_bytes())
    return cfg


def test_parallel_ingest_is_concurrent_ordered_and_deduped(tmp_path):
    cfg = _many_docs(tmp_path)
    cfg.llm.max_parallel = 4
    llm, logs = SlowLLM(), []
    led = run_ingest(cfg, llm, log=logs.append)
    assert llm.peak > 1
    assert llm.calls.count("record_document_facts") == 8  # 2 from setup + 6; the copy never reaches the model
    assert any("identical to monitor_0.pdf" in line for line in logs)
    assert any("[8/8]" in line for line in logs)
    serial = _many_docs(tmp_path / "serial")
    serial.llm.max_parallel = 1
    led1 = run_ingest(serial, SlowLLM(), log=lambda s: None)
    strip = lambda L: [(f.origin, f.field, f.label, f.value, f.sources[0].file.split("/")[-1]) for f in L.facts]
    assert strip(led) == strip(led1)  # same facts in the same order whatever finished first


def test_max_parallel_one_runs_calls_one_at_a_time(tmp_path):
    cfg = _many_docs(tmp_path)
    cfg.llm.max_parallel = 1
    llm = SlowLLM()
    run_ingest(cfg, llm, log=lambda s: None)
    assert llm.peak == 1


def test_one_failing_document_does_not_stop_the_others(tmp_path):
    cfg = _many_docs(tmp_path)

    def boom(content):
        if "monitor_3" in content[-1]["text"]:
            raise RuntimeError("model down")
        return doc_handler(content)

    llm = FakeStructuredLLM({"record_document_facts": boom, "record_candidates": stmt_handler})
    logs = []
    led = run_ingest(cfg, llm, log=logs.append)
    assert any("! monitor_3.pdf: model down" in line for line in logs)
    assert any("monitor_3.pdf: could not be read" in q for q in led.open_questions)
    assert sum(1 for f in led.facts if f.label == "Dell Monitor") >= 6


def test_parallel_map_keeps_order_and_errors():
    def f(x: int) -> int:
        time.sleep(0.03 * (5 - x))
        if x == 2:
            raise ValueError("two")
        return x * 10

    out = parallel_map(f, [0, 1, 2, 3, 4], 5)
    assert [r for r, _ in out] == [0, 10, None, 30, 40]
    assert isinstance(out[2][1], ValueError)


def test_cache_concurrent_writes_lose_nothing(tmp_path):
    cache = Cache(tmp_path / "c")
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda i: cache.put(f"k{i}", {"i": i, "pad": "x" * 5000}), range(200)))
    assert all(cache.get(f"k{i}") == {"i": i, "pad": "x" * 5000} for i in range(200))
    assert not list((tmp_path / "c").glob("*.tmp"))


def test_usage_add_is_thread_safe():
    u = Usage()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: u.add({"input_tokens": 1}), range(2000)))
    assert u.calls == 2000 and u.input_tokens == 2000
