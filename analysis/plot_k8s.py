import argparse
import json
import os
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

APPS = ["cpu", "memory", "io"]
APP_NOME = {"cpu": "cpu-app", "memory": "memory-app", "io": "io-app"}
CFGS = ["baseline", "h1", "h2", "v1", "v2"]
CFG_NOME = {"baseline": "Baseline", "h1": "H1", "h2": "H2", "v1": "V1", "v2": "V2"}
COR = {"baseline": "#257de0", "h1": "#f47230", "h2": "#00b894", "v1": "#f2a600", "v2": "#ee7fac"}
TXT, TXT2, GRADE, FAIXA, REF = "#191919", "#666666", "#e6e6e6", "#f2f2f2", "#8c8c8c"
JANELA = 10 

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRADE, "axes.labelcolor": TXT2,
    "axes.titlecolor": TXT, "xtick.color": TXT2, "ytick.color": TXT2, "axes.grid": True,
    "grid.color": GRADE, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "lines.linewidth": 1.6, "savefig.dpi": 150, "savefig.bbox": "tight",
})


def ler_meta(d):
    meta = {}
    with open(os.path.join(d, "meta.env")) as f:
        for ln in f:
            if "=" in ln:
                k, v = ln.rstrip("\n").split("=", 1)
                meta[k] = v.strip('"')
    for k in ("PRE", "REPEAT"):
        meta[k] = int(meta.get(k) or 0)
    # rodadas antigas nao tem estes campos: valem os tempos do perfil original
    for k, v in (("AQUEC", 2), ("MEDIO_MIN", 5), ("ALTO_MIN", 5), ("DESCIDA", 10)):
        meta[k] = int(meta.get(k) or v)
    for k in ("START_LOCAL", "END_LOCAL", "CLOCK_OFFSET"):
        meta[k] = float(meta.get(k) or 0)
    return meta


DESCIDA_COMUM_MIN = 2   # metricas integradas e % de tempo: todas as rodadas cortadas neste ponto da descida


def fases(meta):
    out, t = [], 0
    if meta["PRE"]:
        out.append(("pre", t, t + meta["PRE"] * 60)); t += meta["PRE"] * 60
    out.append(("aquecimento", t, t + meta["AQUEC"] * 60)); t += meta["AQUEC"] * 60
    for i in range(1, meta["REPEAT"] + 1):
        d = meta["MEDIO_MIN"] * 60 + 10
        out.append((f"medio{i}", t, t + d)); t += d
        d = meta["ALTO_MIN"] * 60 + 10
        out.append((f"alto{i}", t, t + d)); t += d
    out.append(("descida", t, t + meta["DESCIDA"] * 60 + 10))
    return out


def taxa_oferecida(meta, fs):
    nivel = {"pre": "BAIXO", "aquecimento": "BAIXO", "descida": "BAIXO"}
    xs, ys = [], []
    for nome, a, b in fs:
        k = nivel.get(nome, "ALTO" if nome.startswith("alto") else "MEDIO")
        v = float(meta.get(k) or 0)
        xs += [a / 60, b / 60]; ys += [v, v]
    return xs, ys


def ler_k6(d, t0):
    path = os.path.join(d, "k6.csv")
    cols = ["metric_name", "timestamp", "metric_value", "expected_response"]
    df = pd.read_csv(path, usecols=lambda c: c in cols, low_memory=False)
    df = df[df.metric_name.isin(["http_req_duration", "http_req_failed", "dropped_iterations"])]
    df["t"] = df.timestamp.astype(float) - t0
    return df


def janelas_cliente(k6):
    dur = k6[k6.metric_name == "http_req_duration"]
    ok = dur[dur.expected_response.astype(str).str.lower() == "true"]
    fail = k6[(k6.metric_name == "http_req_failed") & (k6.metric_value > 0)]
    drop = k6[k6.metric_name == "dropped_iterations"]
    w = lambda s: (s.t // JANELA * JANELA).astype(int)
    g = pd.DataFrame({
        "p95_ms": ok.groupby(w(ok)).metric_value.quantile(0.95),
        "ok_rps": ok.groupby(w(ok)).size() / JANELA,
        "erro_rps": fail.groupby(w(fail)).size() / JANELA,
        "drop_rps": drop.groupby(w(drop)).metric_value.sum() / JANELA,
    }).fillna({"ok_rps": 0, "erro_rps": 0, "drop_rps": 0}).sort_index()
    g.index.name = "t"
    return g, ok, int(len(dur)), int(len(fail))


def ler_cluster(d, t0, offset, tmax=float('inf')):
    out = {}
    for nome in ("pods", "hpa", "vpa"):
        p = os.path.join(d, f"{nome}.csv")
        df = pd.read_csv(p) if os.path.exists(p) and os.path.getsize(p) > 0 else pd.DataFrame()
        if not df.empty:
            df["t"] = df.ts - offset - t0
            df = df[df.t <= tmax]   # ignora o que o coletor gravou depois da rodada
        out[nome] = df
    pods = out["pods"]
    if not pods.empty:
        pr = pods[(pods.ready == 1) & (pods.phase == "Running")]
        out["serie"] = pd.DataFrame({
            "prontas": pr.groupby("t").size(),
            "cpu_m": pr.groupby("t").cpu_m.mean(),
            "cpu_total_m": pr.groupby("t").cpu_m.sum(),
            "mem_mi": pr.groupby("t").mem_mi.mean(),
            "req_cpu_m": pr.groupby("t").req_cpu_m.mean(),
            "lim_cpu_m": pr.groupby("t").lim_cpu_m.mean(),
            "req_mem_mi": pr.groupby("t").req_mem_mi.mean(),
            "lim_mem_mi": pr.groupby("t").lim_mem_mi.mean(),
            "req_cpu_total": pr.groupby("t").req_cpu_m.sum(),
        }).reindex(sorted(pods.t.unique())).fillna({"prontas": 0, "cpu_total_m": 0, "req_cpu_total": 0})
    else:
        out["serie"] = pd.DataFrame()
    return out


def ler_eventos(d, inicio_vm):
    p = os.path.join(d, "events.json")
    if not os.path.exists(p):
        return []
    try:
        items = json.load(open(p)).get("items", [])
    except json.JSONDecodeError:
        return []
    ev = []
    for e in items:
        ts = e.get("lastTimestamp") or e.get("eventTime") or e.get("firstTimestamp")
        if not ts:
            continue
        t = datetime.fromisoformat(ts.replace("Z", "+00:00").split(".")[0].replace("+00:00", "") + "+00:00").timestamp()
        if t >= inicio_vm - 5:
            ev.append((t, e.get("reason", ""), e.get("count", 1) or 1))
    return ev


def carregar(d):
    meta = ler_meta(d)
    t0 = meta["START_LOCAL"]
    tmax = fases(meta)[-1][2] + 60   # janela da rodada (+60 s): descarta falhas de rede/coletor apos o fim
    k6 = ler_k6(d, t0)
    k6 = k6[k6.t <= tmax]
    win, ok, total, falhas = janelas_cliente(k6)
    cl = ler_cluster(d, t0, meta["CLOCK_OFFSET"], tmax)
    ev = ler_eventos(d, t0 + meta["CLOCK_OFFSET"])
    return dict(dir=d, meta=meta, fases=fases(meta), win=win, ok=ok, total=total, falhas=falhas, ev=ev, **cl)


def integral_min(serie, col, t_fim):
    s = serie[col].dropna()
    s = s[(s.index >= 0) & (s.index <= t_fim)]
    if len(s) < 2:
        return np.nan
    dt = np.diff(np.append(s.index.values, t_fim))
    return float((s.values * dt).sum() / 60)


def metricas(r, slo):
    m, fs, win, se = r["meta"], r["fases"], r["win"], r["serie"]
    t_fim = min(fs[-1][2], fs[-1][1] + DESCIDA_COMUM_MIN * 60 + 10)   # mesmo ponto final em todas as rodadas
    altos = [(a, b) for n, a, b in fs if n.startswith("alto")]
    ok = r["ok"]
    em_alto = ok[np.logical_or.reduce([(ok.t >= a) & (ok.t < b) for a, b in altos])] if altos else ok.iloc[0:0]
    w = win[(win.index >= (fs[0][2] if fs[0][0] == "pre" else 0)) & (win.index <= t_fim)]
    res = {
        "app": m["APP"], "cfg": m["CFG"],
        "p95_alto_ms": round(em_alto.metric_value.quantile(0.95), 1) if len(em_alto) else np.nan,
        "p50_alto_ms": round(em_alto.metric_value.quantile(0.50), 1) if len(em_alto) else np.nan,
        "vazao_max_rps": round(win.ok_rps.rolling(3, min_periods=1).mean().max(), 2),
        "slo_ms": round(slo, 1),
        "pct_tempo_acima_slo": round(100 * (w.p95_ms > slo).sum() / max(w.p95_ms.notna().sum(), 1), 1),
        "erros_pct": round(100 * r["falhas"] / max(r["total"], 1), 2),
        "iteracoes_descartadas": int(r["win"].drop_rps.sum() * JANELA),
    }
    if not se.empty:
        res["replica_min"] = round(integral_min(se, "prontas", t_fim), 1)
        res["cpu_reservada_core_min"] = round(integral_min(se, "req_cpu_total", t_fim) / 1000, 2)
        res["replicas_max"] = int(se.prontas.max())
        mudancas = se.prontas.dropna().diff().fillna(0) != 0
        res["eventos_escala"] = int(mudancas.sum())
        reacao = np.nan
        if m["CFG"].startswith("h") and altos:
            a = altos[0][0]
            antes = se.prontas[se.index <= a].iloc[-1] if (se.index <= a).any() else 1
            depois = se[(se.index > a) & (se.prontas > antes)]
            reacao = round(depois.index[0] - a, 0) if len(depois) else np.nan
        elif m["CFG"].startswith("v"):
            ativ = fs[0][2] if fs[0][0] == "pre" else 0
            base = se[["req_cpu_m", "req_mem_mi"]].dropna().iloc[0]
            mud = se[(se.index > ativ) & ((se.req_cpu_m != base.req_cpu_m) | (se.req_mem_mi != base.req_mem_mi))
                     & se.req_cpu_m.notna()]
            reacao = round(mud.index[0] - ativ, 0) if len(mud) else np.nan
            res["req_cpu_final_m"] = se.req_cpu_m.dropna().iloc[-1]
            res["req_mem_final_mi"] = se.req_mem_mi.dropna().iloc[-1]
        res["tempo_reacao_s"] = reacao
    pods = r["pods"]
    if not pods.empty:
        res["reinicios"] = int(pods.groupby("pod").restarts.max().sum())
        res["oomkilled"] = int(pods[pods.last_reason == "OOMKilled"].groupby("pod").restarts.max().sum())
    res["despejos"] = int(sum(c for _, reason, c in r["ev"] if "Evict" in reason))
    return res


def slo_por_app(rodadas):
    out = {}
    for app in APPS:
        cand = [r for r in rodadas if r["meta"]["APP"] == app]
        if not cand:
            continue
        base = next((r for r in cand if r["meta"]["CFG"] == "baseline"), cand[0])
        _, a, b = next(f for f in base["fases"] if f[0] == "aquecimento")
        ok = base["ok"]
        sel = ok[(ok.t >= a + 30) & (ok.t < b)].metric_value
        out[app] = 3 * sel.quantile(0.95) if len(sel) else np.nan
    return out


def sombrear_altos(ax, fs):
    for n, a, b in fs:
        if n.startswith("alto"):
            ax.axvspan(a / 60, b / 60, color=FAIXA, zorder=0, lw=0)


def rotulo_fases(ax, fs):
    for n, a, b in fs:
        nome = "alto" if n.startswith("alto") else ("médio" if n.startswith("medio") else ("Off" if n == "pre" else n))
        ax.text((a + b) / 120, 1.02, nome, transform=ax.get_xaxis_transform(), ha="center", va="bottom",
                fontsize=7, color=TXT2)


def painel_rodada(r, slo, saida):
    m, fs, win, se, vpa = r["meta"], r["fases"], r["win"], r["serie"], r["vpa"]
    cfg = m["CFG"].split("-")[0]
    cor = COR.get(cfg, COR["baseline"])
    fig, axs = plt.subplots(5, 1, figsize=(9, 11), sharex=True)
    x = win.index / 60

    ax = axs[0]
    tx, ty = taxa_oferecida(m, fs)
    ax.plot(tx, ty, color=REF, ls="--", lw=1.2, label="taxa enviada")
    ax.plot(x, win.ok_rps, color=cor, label="vazão (respostas OK)")
    if win.erro_rps.sum() > 0:
        ax.plot(x, win.erro_rps, color=TXT, lw=1.2, label="erros")
    ax.set_ylabel("req/s"); ax.legend(loc="upper left", fontsize=8)
    rotulo_fases(ax, fs)

    ax = axs[1]
    ax.plot(x, win.p95_ms, color=cor, label="p95")
    if np.isfinite(slo):
        ax.axhline(slo, color=REF, ls="--", lw=1.2, label=f"SLO ({slo:.0f} ms)")
    ax.set_yscale("log"); ax.set_ylabel("latência p95 (ms, log)"); ax.legend(loc="upper left", fontsize=8)

    ax = axs[2]
    if not se.empty:
        ax.step(se.index / 60, se.prontas, where="post", color=cor, label="réplicas prontas")
    hpa = r["hpa"]
    if not hpa.empty:
        h = hpa.drop_duplicates("t").set_index("t")
        ax.step(h.index / 60, h.desired_replicas, where="post", color=REF, ls="--", lw=1.2, label="desejadas (HPA)")
    ax.set_ylabel("réplicas"); ax.set_ylim(0, 4.6); ax.set_yticks(range(5)); ax.legend(loc="upper left", fontsize=8)

    for ax, uso, req, lim, rec, un, tit in (
        (axs[3], "cpu_m", "req_cpu_m", "lim_cpu_m", "cpu", "CPU por pod (m)", "CPU"),
        (axs[4], "mem_mi", "req_mem_mi", "lim_mem_mi", "memory", "memória por pod (MiB)", "Mem"),
    ):
        if not se.empty:
            ax.plot(se.index / 60, se[uso], color=cor, label="uso médio")
            ax.step(se.index / 60, se[req], where="post", color=TXT, lw=1.2, label="request")
            ax.step(se.index / 60, se[lim], where="post", color=TXT2, lw=1.0, ls=":", label="limit")
        if not vpa.empty:
            v = vpa[vpa.resource == rec]
            if not v.empty:
                ax.plot(v.t / 60, v.target, color=REF, ls="--", lw=1.2, label="recomendação VPA (target)")
                ax.fill_between(v.t / 60, v.lower, v.upper, color=REF, alpha=0.12, lw=0, label="lower–upper")
        ax.set_ylabel(un); ax.legend(loc="upper left", fontsize=8, ncol=2)

    for ax in axs:
        sombrear_altos(ax, fs)
    axs[-1].set_xlabel("tempo desde o início da rodada (min)")
    fig.suptitle(f"{APP_NOME[m['APP']]} — {CFG_NOME.get(cfg, cfg)}{m['CFG'][len(cfg):]}"
                 f"{' (' + m['VPA_MODE'] + ')' if m.get('VPA_MODE') else ''}", x=0.06, ha="left",
                 fontsize=12, color=TXT)
    fig.text(0.06, 0.955, "faixas cinza: degraus de carga alta", fontsize=8, color=TXT2)
    fig.savefig(os.path.join(saida, "painel.png")); plt.close(fig)


def painel_app(rods, cfgs, linhas, slo, path, titulo):
    sel = [r for c in cfgs for r in rods if r["meta"]["CFG"] == c]
    if len(sel) < 2:
        return
    fig, axs = plt.subplots(len(linhas), 1, figsize=(9, 2.3 * len(linhas)), sharex=True)
    for r in sel:
        c = r["meta"]["CFG"]; win, se = r["win"], r["serie"]
        for ax, (fonte, col, _, _) in zip(axs, linhas):
            df = win if fonte == "win" else se
            if df.empty or col not in df:
                continue
            if col == "prontas":
                ax.step(df.index / 60, df[col], where="post", color=COR[c], label=CFG_NOME[c])
            else:
                ax.plot(df.index / 60, df[col], color=COR[c], label=CFG_NOME[c])
    for ax, (fonte, col, un, log) in zip(axs, linhas):
        ax.set_ylabel(un)
        if log:
            ax.set_yscale("log")
        if col == "p95_ms" and np.isfinite(slo):
            ax.axhline(slo, color=REF, ls="--", lw=1.2, label="SLO")
        sombrear_altos(ax, sel[0]["fases"])
    axs[0].legend(loc="upper left", ncol=4, fontsize=8)
    rotulo_fases(axs[0], sel[0]["fases"])
    axs[-1].set_xlabel("tempo desde o início da rodada (min)")
    fig.suptitle(titulo, x=0.06, ha="left", fontsize=12, color=TXT)
    fig.savefig(path); plt.close(fig)


def comparativo(resumo, path):
    mets = [("erros_pct", "% de requisições com erro"), ("p95_alto_ms", "p95 nos degraus altos (ms)"),
            ("replica_min", "réplica·min"), ("pct_tempo_acima_slo", "% do tempo com p95 > SLO")]
    apps = [a for a in APPS if a in set(resumo.app)]
    if not apps:
        return
    fig, axs = plt.subplots(len(mets), len(apps), figsize=(3.4 * len(apps), 2.6 * len(mets)), squeeze=False)
    for j, app in enumerate(apps):
        d = resumo[resumo.app == app].set_index("cfg").reindex(CFGS).dropna(how="all")
        for i, (col, tit) in enumerate(mets):
            ax = axs[i][j]
            if col not in d:
                ax.set_visible(False); continue
            vals = d[col].astype(float)
            bars = ax.bar(range(len(vals)), vals.fillna(0), color=[COR[c] for c in vals.index],
                          width=0.7, edgecolor="white", linewidth=2)
            for b, v in zip(bars, vals):
                if np.isfinite(v):
                    ax.text(b.get_x() + b.get_width() / 2, b.get_height(), f"{v:.0f}" if v >= 10 else f"{v:.1f}",
                            ha="center", va="bottom", fontsize=7, color=TXT)
            ax.set_xticks(range(len(vals))); ax.set_xticklabels([CFG_NOME[c] for c in vals.index])
            ax.grid(axis="x", visible=False)
            if i == 0:
                ax.set_title(APP_NOME[app], fontsize=10)
            if j == 0:
                ax.set_ylabel(tit)
    fig.suptitle("Comparação entre configurações", x=0.02, ha="left", fontsize=12, color=TXT)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def calibracao(d):
    meta = ler_meta(d)
    k6 = ler_k6(d, meta["START_LOCAL"])
    win, _, _, _ = janelas_cliente(k6)
    mx = float(meta.get("MAX_RATE") or 0); mn = 0.5
    t_rampa = 300
    oferta = np.clip(mn + (mx - mn) * (win.index + JANELA / 2) / t_rampa, mn, mx)
    base = win.p95_ms.iloc[:6].median()
    erro_frac = win.erro_rps / (win.ok_rps + win.erro_rps).replace(0, np.nan)
    sat = (win.p95_ms > 3 * base) | (erro_frac > 0.01) | (win.ok_rps < 0.8 * oferta)
    idx = [i for i in range(len(sat) - 1) if sat.iloc[i] and sat.iloc[i + 1]]
    C = float(oferta[idx[0] - 1]) if idx and idx[0] > 0 else np.nan

    fig, axs = plt.subplots(2, 1, figsize=(7, 6), sharex=True)
    axs[0].plot(oferta, win.p95_ms, color=COR["baseline"], marker="o", ms=3, label="p95")
    axs[0].set_yscale("log"); axs[0].set_ylabel("latência p95 (ms, log)")
    axs[1].plot(oferta, oferta, color=REF, ls="--", lw=1.2, label="taxa enviada")
    axs[1].plot(oferta, win.ok_rps, color=COR["baseline"], marker="o", ms=3, label="vazão (respostas OK)")
    axs[1].set_ylabel("req/s"); axs[1].set_xlabel("taxa enviada (req/s)")
    for ax in axs:
        if np.isfinite(C):
            ax.axvline(C, color=TXT2, lw=1, ls=":")
        ax.legend(loc="upper left", fontsize=8)
    if np.isfinite(C):
        axs[0].text(C, 0.08, f" C ≈ {C:.2f} req/s", transform=axs[0].get_xaxis_transform(),
                    va="bottom", fontsize=8, color=TXT)
    fig.suptitle(f"Calibração — {APP_NOME.get(meta['APP'], meta['APP'])} (1 pod)", x=0.06, ha="left",
                 fontsize=12, color=TXT)
    fig.savefig(os.path.join(d, "calibracao.png")); plt.close(fig)
    print(f"[calibracao] {d}: C sugerido = {C:.2f} req/s" if np.isfinite(C) else
          f"[calibracao] {d}: saturacao nao detectada; aumente MAX_RATE")
    if np.isfinite(C):
        print(f"  niveis: BAIXO={0.3 * C:.2f}  MEDIO={C:.2f}  ALTO={2.5 * C:.2f}   (confira no grafico antes de usar)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results/k8s")
    ap.add_argument("--calibracao", help="diretorio de uma rodada de calibracao")
    a = ap.parse_args()
    if a.calibracao:
        calibracao(a.calibracao); return

    rodadas = []
    for app in APPS:
        base = os.path.join(a.results, app)
        if not os.path.isdir(base):
            continue
        for cfg in sorted(os.listdir(base)):
            d = os.path.join(base, cfg)
            if cfg.startswith(("calibracao", "_")) or not os.path.exists(os.path.join(d, "meta.env")):
                continue
            print(f"[load] {d}")
            rodadas.append(carregar(d))
    if not rodadas:
        print("nenhuma rodada encontrada"); return

    slo = slo_por_app(rodadas)
    linhas = []
    for r in rodadas:
        app = r["meta"]["APP"]
        painel_rodada(r, slo.get(app, np.nan), r["dir"])
        linhas.append(metricas(r, slo.get(app, np.nan)))

    for app in APPS:
        rods = [r for r in rodadas if r["meta"]["APP"] == app]
        if not rods:
            continue
        s = slo.get(app, np.nan)
        painel_app(rods, ["baseline", "h1", "h2"],
                   [("win", "ok_rps", "vazão (req/s)", False), ("win", "p95_ms", "p95 (ms, log)", True),
                    ("serie", "prontas", "réplicas prontas", False), ("serie", "cpu_total_m", "CPU total (m)", False)],
                   s, os.path.join(a.results, app, "painel_hpa.png"), f"{APP_NOME[app]} — Baseline × H1 × H2")
        painel_app(rods, ["baseline", "v1", "v2"],
                   [("win", "p95_ms", "p95 (ms, log)", True), ("serie", "req_cpu_m", "request CPU (m)", False),
                    ("serie", "cpu_m", "uso CPU (m)", False), ("serie", "req_mem_mi", "request memória (MiB)", False),
                    ("serie", "mem_mi", "uso memória (MiB)", False)],
                   s, os.path.join(a.results, app, "painel_vpa.png"), f"{APP_NOME[app]} — Baseline × V1 × V2")

    resumo = pd.DataFrame(linhas)
    resumo["_o"] = resumo.cfg.map({c: i for i, c in enumerate(CFGS)}).fillna(99)
    resumo["_a"] = resumo.app.map({c: i for i, c in enumerate(APPS)})
    resumo = resumo.sort_values(["_a", "_o", "cfg"]).drop(columns=["_o", "_a"])
    resumo.to_csv(os.path.join(a.results, "resumo.csv"), index=False)
    comparativo(resumo[resumo.cfg.isin(CFGS)], os.path.join(a.results, "comparativo.png"))
    print(resumo.to_string(index=False))
    print(f"[ok] resumo.csv, comparativo.png e paineis em {a.results}")


if __name__ == "__main__":
    main()
