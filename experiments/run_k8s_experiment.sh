#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=levels.env
source "$ROOT/experiments/levels.env"

APP="${1:?uso: $0 <cpu|memory|io> <baseline|h1|h2|v1|v2|calibracao>}"
CFG="${2:?uso: $0 <cpu|memory|io> <baseline|h1|h2|v1|v2|calibracao>}"

case "$APP" in
  cpu)    WL=cpu-app;    KIND=deployment;  MANIFEST=k8s/10-cpu-app.yaml;    PORT=8012; P=CPU ;;
  memory) WL=memory-app; KIND=deployment;  MANIFEST=k8s/20-memory-app.yaml; PORT=8112; P=MEMORY ;;
  io)     WL=io-app;     KIND=statefulset; MANIFEST=k8s/30-io-app.yaml;     PORT=8212; P=IO ;;
  *) echo "app invalida: $APP"; exit 1 ;;
esac

var() { local n="${P}_$1"; echo "${!n:-}"; }
QUERY="$(var QUERY)"

POLICY=""; VPA_MODE=""
case "$CFG" in
  baseline|calibracao) ;;
  h1|h2) POLICY="k8s/autoscaling/hpa/$APP-$CFG.yaml" ;;
  v1|v2) POLICY="k8s/autoscaling/vpa/$APP-$CFG.yaml"
         VPA_MODE="$(sed -n 's/^ *updateMode: *\([A-Za-z]*\).*/\1/p' "$ROOT/$POLICY")"
         PRE="${PRE:-2}"; REPEAT="${REPEAT:-1}" ;;
  *) echo "configuracao invalida: $CFG"; exit 1 ;;
esac
PRE="${PRE:-0}"; REPEAT="${REPEAT:-1}"; REPOUSO="${REPOUSO:-20}"
AQUEC="${AQUEC:-2}"; MEDIO_MIN="${MEDIO_MIN:-2}"; ALTO_MIN="${ALTO_MIN:-3}"
# h1 precisa de >5 min na descida: a janela padrao de scale-down do HPA e de 300 s
DESCIDA="${DESCIDA:-$([ "$CFG" = h1 ] && echo 6 || echo 2)}"

if [ "$CFG" = calibracao ]; then
  [ -n "$(var MAX_RATE)" ] || { echo "defina ${P}_MAX_RATE em experiments/levels.env"; exit 1; }
else
  for L in BAIXO MEDIO ALTO; do
    [ -n "$(var $L)" ] || { echo "defina ${P}_$L em experiments/levels.env (calibre antes: $0 $APP calibracao)"; exit 1; }
  done
fi

command -v k6 >/dev/null || { echo "k6 nao encontrado (https://grafana.com/docs/k6/latest/set-up/install-k6/)"; exit 1; }

OUT="$ROOT/results/k8s/$APP/$CFG${SUFIXO:-}"
if [ -d "$OUT" ] && [ -n "$(ls -A "$OUT")" ] && [ "${FORCE:-0}" != 1 ]; then
  echo "$OUT ja existe (use FORCE=1 para sobrescrever)"; exit 1
fi
mkdir -p "$OUT"
REMOTE="/tmp/rodada-$APP-$CFG${SUFIXO:-}"

vm() { $VM_SSH "$@"; }
log() { echo "[$(date +%H:%M:%S)] $*"; }

#reset
if [ "${NO_RESET:-0}" != 1 ]; then
  log "reset: removendo HPA/VPA e reiniciando $WL com os recursos do manifesto"
  vm "kubectl -n poi delete hpa --all --ignore-not-found
      kubectl -n poi delete vpa --all --ignore-not-found 2>/dev/null || true
      kubectl -n poi delete verticalpodautoscalercheckpoints --all --ignore-not-found 2>/dev/null || true"
  vm kubectl apply -f - < "$ROOT/$MANIFEST" >/dev/null
  vm "kubectl -n poi scale $KIND/$WL --replicas=1 &&
      kubectl -n poi rollout restart $KIND/$WL &&
      kubectl -n poi rollout status $KIND/$WL --timeout=300s"
  for _ in $(seq 60); do   # espera sobrarem so o pod novo
    n="$(vm "kubectl -n poi get pods -l app=$WL --no-headers 2>/dev/null | wc -l")"
    [ "$n" = 1 ] && break; sleep 3
  done
  log "repouso de ${REPOUSO}s"; sleep "$REPOUSO"
fi

#politica
if [ -n "$POLICY" ]; then
  cp "$ROOT/$POLICY" "$OUT/politica.yaml"
  if [ -n "$VPA_MODE" ] && [ "$PRE" -gt 0 ]; then
    log "aplicando $POLICY com updateMode Off (fase de observacao de ${PRE} min)"
    sed 's/^\( *updateMode:\).*/\1 "Off"/' "$ROOT/$POLICY" | vm kubectl apply -f -
  else
    log "aplicando $POLICY"; vm kubectl apply -f - < "$ROOT/$POLICY"
  fi
fi

#coletor
vm "cat > /tmp/collect_cluster.py" < "$ROOT/experiments/collect_cluster.py"
vm "pkill -f '[c]ollect_cluster.py' || true; rm -rf $REMOTE && mkdir -p $REMOTE"
vm "nohup python3 /tmp/collect_cluster.py --app $WL --out $REMOTE > $REMOTE/collect.log 2>&1 < /dev/null &
    echo \$! > $REMOTE/collect.pid"
log "coletor iniciado na VM ($REMOTE)"

finish() {
  set +e
  [ -n "${SWITCH_PID:-}" ] && kill "$SWITCH_PID" 2>/dev/null
  log "encerrando coletor e copiando resultados"
  vm "kill \$(cat $REMOTE/collect.pid) 2>/dev/null; sleep 2
      kubectl -n poi get events --sort-by=.lastTimestamp -o wide > $REMOTE/events.txt
      kubectl -n poi get events -o json > $REMOTE/events.json
      kubectl -n poi logs -l app=$WL --prefix --tail=-1 --since=${DUR:-3600}s 2>/dev/null \
        | grep 'GET /work' | sed 's/^\[\([^]]*\)\].*/\1/' | sort | uniq -c > $REMOTE/requests_por_pod.txt
      kubectl -n poi get hpa,pods -o wide > $REMOTE/estado_final.txt 2>&1
      kubectl -n poi get vpa -o yaml >> $REMOTE/estado_final.txt 2>/dev/null; true"
  vm "tar -C $REMOTE -cf - ." | tar -C "$OUT" -xf -
  END_LOCAL="$(date +%s.%N)"
  cat > "$OUT/meta.env" <<EOF
APP=$APP
CFG=$CFG${SUFIXO:-}
WORKLOAD=$WL
POLICY=$POLICY
VPA_MODE=$VPA_MODE
QUERY=$QUERY
BAIXO=$(var BAIXO)
MEDIO=$(var MEDIO)
ALTO=$(var ALTO)
MAX_RATE=$(var MAX_RATE)
PRE=$PRE
REPEAT=$REPEAT
AQUEC=$AQUEC
MEDIO_MIN=$MEDIO_MIN
ALTO_MIN=$ALTO_MIN
DESCIDA=$DESCIDA
START_LOCAL=${START_LOCAL:-}
END_LOCAL=$END_LOCAL
CLOCK_OFFSET=${OFFSET:-0}
K6_VERSION="$(k6 version 2>/dev/null | head -1)"
EOF
  log "resultados em $OUT"
  log "distribuicao de requisicoes por pod (valide que as replicas novas receberam trafego):"
  cat "$OUT/requests_por_pod.txt"
}
trap finish EXIT

T0="$(date +%s.%N)"; TVM="$(vm date +%s.%N)"; T1="$(date +%s.%N)"
OFFSET="$(LC_ALL=C awk -v a="$T0" -v b="$T1" -v v="$TVM" 'BEGIN{printf "%.3f", v-(a+b)/2}')"
log "offset de relogio VM-notebook: ${OFFSET}s"

if [ -n "$VPA_MODE" ] && [ "$PRE" -gt 0 ]; then
  ( sleep $((PRE * 60))
    echo "[$(date +%H:%M:%S)] VPA: trocando updateMode Off -> $VPA_MODE"
    vm kubectl apply -f - < "$ROOT/$POLICY" ) &
  SWITCH_PID=$!
fi

#carga
START_LOCAL="$(date +%s.%N)"
BASE_URL="http://$LB_HOST:$PORT"
if [ "$CFG" = calibracao ]; then
  DUR=$((6 * 60 + 60))
  log "calibracao: rampa ate $(var MAX_RATE) req/s em $BASE_URL/work?$QUERY"
  k6 run -e BASE_URL="$BASE_URL" -e QUERY="$QUERY" -e MAX_RATE="$(var MAX_RATE)" \
    --out csv="$OUT/k6.csv" --summary-export="$OUT/k6_summary.json" \
    "$ROOT/loadtest/k6/calibracao.js" 2>&1 | tee "$OUT/k6.log"
else
  DUR=$(( (PRE + AQUEC + REPEAT * (MEDIO_MIN + ALTO_MIN) + DESCIDA) * 60 + 120 ))
  log "perfil: baixo=$(var BAIXO) medio=$(var MEDIO) alto=$(var ALTO) req/s, PRE=${PRE}m REPEAT=$REPEAT (~$((DUR / 60)) min)"
  k6 run -e BASE_URL="$BASE_URL" -e QUERY="$QUERY" \
    -e BAIXO="$(var BAIXO)" -e MEDIO="$(var MEDIO)" -e ALTO="$(var ALTO)" \
    -e PRE="$PRE" -e REPEAT="$REPEAT" -e AQUEC="$AQUEC" -e MEDIO_MIN="$MEDIO_MIN" -e ALTO_MIN="$ALTO_MIN" -e DESCIDA="$DESCIDA" \
    --out csv="$OUT/k6.csv" --summary-export="$OUT/k6_summary.json" \
    "$ROOT/loadtest/k6/profile.js" 2>&1 | tee "$OUT/k6.log"
fi
