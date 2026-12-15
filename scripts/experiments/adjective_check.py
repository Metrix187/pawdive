# dev-set experiment behind D38: does letting the adjective pick between look-alikes earn its keep?
# runs every dev task whose words carry a colour / size / filled-hollow word, a few times, with the check on and off.
# usage: python scripts/experiments/adjective_check.py [repeats]   (repo root, PYTHONPATH=.)
import collections, json, sys
from fixtures.variants import PLAN, tasks_for
from pawdive.bench.harness import Rig
from pawdive.config import load_config
from pawdive.perception.lookalike import qualifier
from pawdive.runtime import GpuSampler, build_provider

N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
base = load_config()
todo = [t for v in PLAN if v.startswith("dev") for t in tasks_for(v) if t["category"] != "fast" and qualifier(t["instruction"])]
out = {}
prov = build_provider(base)
gpu = GpuSampler(0.1)
with gpu:
    for on in (True, False):
        cfg = base.model_copy(update={"model": base.model.model_copy(update={"adjective_check": on})})
        res = collections.defaultdict(lambda: [0, 0])
        seen = collections.Counter()
        ms = []
        with Rig(cfg, prov) as rig:
            rig.ctl.provider = prov
            real_close, prov.close = prov.close, lambda: None       # the second pass wants the same loaded model
            cur = None
            for t in todo:
                if t["variant"] != cur:
                    cur = t["variant"]
                    rig.use(cur)
                for _ in range(N):
                    row = rig.run_task(t)
                    res[t["id"]][0] += row["success"]; res[t["id"]][1] += 1
                    for e in rig.log.find("lookalike", row["log_seq"][0]):
                        seen[e["outcome"]] += 1; ms.append(e.get("ms", 0))
                    gpu.breathe()
        prov.close = real_close
        ms.sort()
        key = "check_on" if on else "check_off"
        out[key] = {"passed": sum(v[0] for v in res.values()), "of": sum(v[1] for v in res.values()),
                    "by_task": {k: f"{v[0]}/{v[1]}" for k, v in res.items()}, "outcomes": dict(seen),
                    "check_ms_p50": ms[len(ms) // 2] if ms else None, "check_ms_max": ms[-1] if ms else None}
        print(key, json.dumps(out[key]), flush=True)
prov.close()
json.dump({"repeats": N, "tasks": [t["id"] + ": " + t["instruction"] for t in todo], **out},
          open("artifacts/tmp/adjective_check.json", "w"), indent=1)
