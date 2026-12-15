# run the tasks of one or more variants through the real rig and print what happened. for poking at a change
# without sitting through a whole family. dev variants only, by design: this is a tuning tool.
# usage: python scripts/experiments/run_variant.py dev4 [task-id-substring]   (repo root, PYTHONPATH=.)
import json, sys
from fixtures.variants import tasks_for
from pawdive.bench.harness import Rig
from pawdive.config import load_config
from pawdive.runtime import GpuSampler, build_provider

names = sys.argv[1].split(",")
assert all(n.startswith("dev") for n in names), "dev variants only. held-out sets get run once, through the real eval"
only = sys.argv[2] if len(sys.argv) > 2 else ""
cfg = load_config()
gpu = GpuSampler(0.1)
prov = build_provider(cfg)
ok = n = 0
with gpu, Rig(cfg, prov) as rig:
    for v in names:
        rig.use(v)
        for t in tasks_for(v):
            if only and only not in t["id"]:
                continue
            row = rig.run_task(t)
            n += 1; ok += row["success"]
            print(("ok  " if row["success"] else "FAIL"), row["task"], row["agent_status"], "first", row["ms_to_first_action"], "total", row["ms_total"],
                  [(s["kind"], s["route"], s["gate"], s["reason"], s["verify"], s["inference_ms"], s["text_ms"]) for s in row["steps"]],
                  "|", row["instruction"], "| missing", row["missing"], "extra", row["extra"], "|", row["agent_detail"][:90], flush=True)
            gpu.breathe()
print(json.dumps({"passed": ok, "of": n, "gpu_peak_mib": round(gpu.peak_mib())}))
