"""Export actual LangSmith run trees locally or opt in to hosting two mock traces."""
import json
import os
import time
from pathlib import Path

from langchain_core.tracers.langchain import LangChainTracer
from langsmith import Client, tracing_context

from .graph import load_day, run


class FileTracer(LangChainTracer):
    """Keep LangChain's LangSmith RunTree callbacks, replace network transport only."""
    def __init__(self, path):
        super().__init__(client=Client(api_url="http://localhost:1984", auto_batch_tracing=False,
                                       info={"version": "local"}))
        self.path = path

    def _persist_run_single(self, run):
        pass

    @staticmethod
    def _update_run_single(run):
        pass

    def _persist_run(self, run):
        def export(node):
            keys = ("id", "trace_id", "parent_run_id", "name", "run_type", "start_time",
                    "end_time", "inputs", "outputs", "error", "dotted_order")
            row = {k: getattr(node, k) for k in keys}
            if row["error"]:
                row["error"] = row["error"].replace(str(Path.cwd()), "<project>")
            row["child_runs"] = [export(child) for child in node.child_runs]
            return row
        self.path.write_text(json.dumps(export(run), indent=2, default=str, ensure_ascii=False))
        super()._persist_run(run)


def record(folder, share=False):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if share and not os.getenv("LANGSMITH_API_KEY"):
        raise SystemExit("Set LANGSMITH_API_KEY to share the two synthetic traces.")
    client = Client(auto_batch_tracing=False) if share else None
    links = {}
    for label in ("success", "failure"):
        day = load_day()
        day["visits"] = day["visits"][:2]
        day["waiting"] = []
        if label == "failure":
            day["visits"][1]["tech"] = day["visits"][0]["tech"]
        tracer = (LangChainTracer(client=client, project_name="shramii-repair") if share
                  else FileTracer(folder / f"{label}.json"))
        with tracing_context(enabled=share, client=client, project_name="shramii-repair"):
            try:
                run(day, config={"callbacks": [tracer], "run_name": f"Mock visits / {label}"})
            except ValueError as exc:
                if label != "failure" or str(exc) != "Invalid or duplicate reservation":
                    raise
            else:
                if label == "failure":
                    raise AssertionError("Duplicate input should have failed")
        root = tracer.latest_run
        if not root or bool(root.error) != (label == "failure"):
            raise RuntimeError("Unexpected trace status")
        print(label, root.id)
        if share:
            for attempt in range(6):
                try:
                    remote = client.read_run(root.id)
                    if remote.end_time and bool(remote.error) == bool(root.error):
                        break
                except Exception:
                    if attempt == 5:
                        raise
                time.sleep(2)
            else:
                raise RuntimeError("Hosted run did not finish")
            links[label] = client.share_run(root.id)
            (folder / "links.json").write_text(json.dumps(links, indent=2))
            print(links[label])
