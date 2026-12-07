import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import time

NS = "poi"
RUNNING = True


def stop(*_):
    global RUNNING
    RUNNING = False


def kubectl_json(*args):
    try:
        out = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    return json.loads(out.stdout)


def cpu_m(q):
    if q in (None, ""):
        return ""
    q = str(q)
    if q.endswith("n"):
        return round(int(q[:-1]) / 1e6, 1)
    if q.endswith("u"):
        return round(int(q[:-1]) / 1e3, 1)
    if q.endswith("m"):
        return float(q[:-1])
    return float(q) * 1000


MEM = {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024, "K": 1e3 / 2**20, "M": 1e6 / 2**20, "G": 1e9 / 2**20}


def mem_mi(q):
    if q in (None, ""):
        return ""
    q = str(q)
    for suf in ("Ki", "Mi", "Gi", "K", "M", "G"):
        if q.endswith(suf):
            return round(float(q[: -len(suf)]) * MEM[suf], 1)
    return round(float(q) / 2**20, 1)


def writer(path, header):
    new = not os.path.exists(path)
    f = open(path, "a", newline="")
    w = csv.writer(f)
    if new:
        w.writerow(header)
    return f, w


def collect(app, files):
    ts = round(time.time(), 2)
    sel = f"app={app}"

    usage = {}
    m = kubectl_json("get", "--raw", f"/apis/metrics.k8s.io/v1beta1/namespaces/{NS}/pods?labelSelector=app%3D{app}")
    for item in (m or {}).get("items", []):
        c = item["containers"][0]["usage"]
        usage[item["metadata"]["name"]] = (cpu_m(c.get("cpu")), mem_mi(c.get("memory")))

    pods = kubectl_json("-n", NS, "get", "pods", "-l", sel, "-o", "json") or {"items": []}
    f, w = files["pods"]
    for p in pods["items"]:
        name = p["metadata"]["name"]
        if p["metadata"].get("deletionTimestamp"):
            phase = "Terminating"
        else:
            phase = p["status"].get("phase", "")
        cs = (p["status"].get("containerStatuses") or [{}])[0]
        spec_res = p["spec"]["containers"][0].get("resources", {})
        res = cs.get("resources") or spec_res
        req, lim = res.get("requests", {}), res.get("limits", {})
        last = (cs.get("lastState") or {}).get("terminated") or {}
        u = usage.get(name, ("", ""))
        w.writerow([ts, name, phase, int(bool(cs.get("ready"))), u[0], u[1],
                    cpu_m(req.get("cpu")), mem_mi(req.get("memory")),
                    cpu_m(lim.get("cpu")), mem_mi(lim.get("memory")),
                    cs.get("restartCount", 0), last.get("reason", "")])
    f.flush()

    hpa = kubectl_json("-n", NS, "get", "hpa", app, "-o", "json")
    if hpa:
        f, w = files["hpa"]
        st = hpa.get("status", {})
        targets = {mt["resource"]["name"]: mt["resource"]["target"].get("averageUtilization")
                   for mt in hpa["spec"].get("metrics", []) if mt["type"] == "Resource"}
        current = {mt["resource"]["name"]: mt["resource"]["current"].get("averageUtilization")
                   for mt in st.get("currentMetrics") or [] if mt.get("type") == "Resource"}
        for res, tgt in targets.items():
            w.writerow([ts, st.get("currentReplicas", ""), st.get("desiredReplicas", ""), res,
                        current.get(res, ""), tgt])
        f.flush()

    vpa = kubectl_json("-n", NS, "get", "vpa", app, "-o", "json")
    if vpa:
        f, w = files["vpa"]
        mode = vpa["spec"].get("updatePolicy", {}).get("updateMode", "")
        recs = (vpa.get("status", {}).get("recommendation") or {}).get("containerRecommendations", [])
        for r in recs:
            for res, conv in (("cpu", cpu_m), ("memory", mem_mi)):
                w.writerow([ts, mode, r["containerName"], res,
                            conv(r.get("target", {}).get(res)), conv(r.get("lowerBound", {}).get(res)),
                            conv(r.get("upperBound", {}).get(res)), conv(r.get("uncappedTarget", {}).get(res))])
        f.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, help="cpu-app | memory-app | io-app")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=15)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    files = {
        "pods": writer(os.path.join(a.out, "pods.csv"),
                       ["ts", "pod", "phase", "ready", "cpu_m", "mem_mi", "req_cpu_m", "req_mem_mi",
                        "lim_cpu_m", "lim_mem_mi", "restarts", "last_reason"]),
        "hpa": writer(os.path.join(a.out, "hpa.csv"),
                      ["ts", "current_replicas", "desired_replicas", "metric", "current_util", "target_util"]),
        "vpa": writer(os.path.join(a.out, "vpa.csv"),
                      ["ts", "mode", "container", "resource", "target", "lower", "upper", "uncapped"]),
    }
    print(f"[collect] {a.app} a cada {a.interval}s -> {a.out}", flush=True)
    while RUNNING:
        t0 = time.time()
        try:
            collect(a.app, files)
        except Exception as e:
            print(f"[collect] erro: {e}", file=sys.stderr, flush=True)
        while RUNNING and time.time() - t0 < a.interval:
            time.sleep(0.5)
    for f, _ in files.values():
        f.close()
    print("[collect] fim", flush=True)


if __name__ == "__main__":
    main()
