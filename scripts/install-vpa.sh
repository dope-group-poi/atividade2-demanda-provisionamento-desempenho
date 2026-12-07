set -euo pipefail

DIR="${VPA_DIR:-$HOME/autoscaler}"

echo "== versao do cluster"
kubectl version | grep -i server

echo "== metrics-server (pre-requisito do recommender)"
kubectl get apiservice v1beta1.metrics.k8s.io

command -v openssl >/dev/null || { echo "instalando openssl (gera o certificado do webhook)"; sudo apt-get install -y openssl; }

if [ ! -d "$DIR/.git" ]; then
  git clone https://github.com/kubernetes/autoscaler.git "$DIR"
fi
cd "$DIR/vertical-pod-autoscaler"
git fetch --tags --quiet

TAG="${VPA_TAG:-$(git tag -l 'vertical-pod-autoscaler-*' | sort -V | tail -1)}"
echo "== usando $TAG"
git checkout --quiet "$TAG"

./hack/vpa-up.sh

echo "== aguardando componentes"
for d in vpa-recommender vpa-updater vpa-admission-controller; do
  kubectl -n kube-system rollout status deploy/"$d" --timeout=180s
done

echo "== verificacao"
kubectl -n kube-system get pods | grep vpa
kubectl get crd | grep verticalpodautoscaler
kubectl get mutatingwebhookconfiguration | grep -i vpa || true

echo
echo "[ok] VPA instalado ($TAG)."
echo "     Confira no README desta tag se o modo InPlaceOrRecreate e suportado"
echo "     (e se exige feature gate). Se nao for, use updateMode: Initial nas politicas V2."
