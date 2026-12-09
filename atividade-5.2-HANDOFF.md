# Atividade 5.2 (HPA e VPA): passagem de bastão

Este documento permite a outra pessoa continuar a atividade em outro computador sem depender de quem começou. Ele registra **onde paramos, o que foi decidido (e por quê), como preparar a máquina e o que falta**. Branch de trabalho: `hpa-vpa`.

Escrito em 2026-12-08. Se algo aqui divergir do código, vale o código; avise e corrija este arquivo.

---

## 1. Estado atual

| Etapa | Status |
|---|---|
| Ajustes dos manifestos (cpu-app 500m, io-app `Parallel`) | Feito |
| metrics-server verificado, VPA 1.8.1 instalado | Feito |
| 12 políticas (6 HPA + 6 VPA) em `k8s/autoscaling/` | Feito |
| Teste das políticas no cluster (H2, V1 e V2 aceitas) | Feito |
| Calibração das 3 apps e `levels.env` | Feito |
| **Rodadas (15)** | **15 de 15 concluídas. Todas as rodadas estão feitas.** Falta a análise final, o relatório e a demonstração (§10) |
| Gráficos e análise final | Falta (só depois das rodadas) |
| Prints do Horizon, relatório docx, demonstração, formulário | Falta |

**Não há mais rodadas a fazer.** A próxima ação é a análise final e o relatório (§10): `python analysis/plot_k8s.py` já gera `resumo.csv`, `comparativo.png` e os painéis (`painel_hpa.png`, `painel_vpa.png` por app, commitados em `results/k8s/`). A V1 e a V2 da mesma app precisam ter o mesmo perfil (ver os achados da `memory v1` e `memory v2` em §8). O perfil encurtado foi validado pela `cpu h2` (§4.4). O baseline da cpu já está em `results/k8s/cpu/baseline`; os baselines com `_` no nome são históricos e não valem para a comparação (§4.6).

---

## 2. Ambiente (herdado da 5.1)

- **VM** `vm-poi-grupo12-k8s`: general.large, 4 vCPUs, 7,8 GiB, Ubuntu 24.04. **Minikube de um nó** (`--cpus=4 --memory=6144`), Kubernetes v1.37.0.
- **Acesso:** Load Balancer `150.165.85.77`. SSH na porta **2212**; aplicações nas portas **8012 (cpu)**, **8112 (memory)** e **8212 (io)**.
- **Namespace** `poi`. Chave SSH: `key-poi-grupo12-k8s.pem` (**não está no repositório**; peça por canal seguro e use `chmod 600`).
- **metrics-server** com `--metric-resolution=60s`: uso de CPU e memória só atualiza a cada ~60 s (gráficos em degraus).
- **VPA 1.8.1** (imagem `registry.k8s.io/autoscaling/vpa-recommender:1.8.1`). O `install-vpa.sh` imprimiu a tag `vertical-pod-autoscaler-chart-0.18.0` (tag de chart), mas a imagem instalada é a 1.8.1.
- **Recursos de cada app:**

| App | Request | Limit | Obs. |
|---|---|---|---|
| cpu-app | 500m / 128Mi | 1 CPU / 256Mi | 1 worker (GIL): satura em ~1 core |
| memory-app | 250m / 256Mi | 1 CPU / 640Mi | retém memória; OOM sob carga |
| io-app (StatefulSet) | 100m / 128Mi | 1 CPU / 256Mi | `podManagementPolicy: Parallel`, PVC 1Gi |

---

## 3. Preparar o novo computador

1. **Repositório:**
   ```
   git clone git@github.com:dope-group-poi/atividade2-demanda-provisionamento-desempenho.git
   cd atividade2-demanda-provisionamento-desempenho && git checkout hpa-vpa && git pull
   ```
2. **Chave SSH** em `~/.ssh/key-poi-grupo12-k8s.pem` com `chmod 600`. O `experiments/levels.env` usa `$HOME/.ssh/key-poi-grupo12-k8s.pem`; se o caminho for outro, ajuste só o `VM_SSH` desse arquivo (localmente, sem commitar).
3. **Função `vm`** no shell (funciona em bash e zsh; **não use variável `$VM`**, que quebra no zsh):
   ```
   cat >> ~/.zshrc <<'EOF'      # ou ~/.bashrc
   vm() { ssh -i ~/.ssh/key-poi-grupo12-k8s.pem -p 2212 ubuntu@150.165.85.77 "$@"; }
   EOF
   source ~/.zshrc
   vm kubectl get nodes          # deve listar o nó minikube Ready
   ```
   Uso: `vm kubectl -n poi get pods`; com arquivo local: `vm kubectl apply -f - < k8s/arquivo.yaml`; com pipe, entre aspas: `vm "kubectl get pods | grep vpa"`. Se aparecer `localhost:8080 connection refused`, a função não está definida e o `kubectl` rodou na máquina local.
4. **k6** (versão usada: v2.4.0): https://grafana.com/docs/k6/latest/set-up/install-k6/ (`brew install k6` no macOS). Confirme com `k6 version`.
5. **Python** para a análise: `python3 -m venv .venv && source .venv/bin/activate && pip install pandas matplotlib numpy`. (O `requirements.txt` traz também as apps, que a análise não usa.)
6. **Relógio** sincronizado nesta máquina e na VM (`timedatectl`). O orquestrador mede e corrige o offset, mas é melhor evitar surpresas.
7. **Teste de ponta a ponta** (sem carga): `vm kubectl -n poi get hpa,vpa,pods`. Não deve haver HPA nem VPA; devem existir `cpu-app`, `memory-app` e `io-app-0`.

**Só uma pessoa roda rodadas por vez.** O cluster tem 1 nó; duas execuções simultâneas se atrapalham e invalidam os dados.

---

## 4. Decisões tomadas e por quê

### 4.1 Ferramenta de carga: k6
O `loadtest/loadtest.py` (Python/httpx) da atividade anterior não serve para HPA/VPA: reusa conexões (o kube-proxy balanceia por conexão, então réplicas novas não recebem tráfego), dispara N requisições e termina em segundos (HPA reage em 15 a 60 s e o VPA em minutos) e lê `/stats` por um Service, que cai em um pod aleatório. O k6 usa taxa de chegada aberta (`ramping-arrival-rate`) e `noConnectionReuse`.

### 4.2 Origem da carga: o computador local, contra o Load Balancer
Não consome os 4 vCPUs do Minikube. Custo: ruído de rede vira limitação declarada, e acima de ~100 req/s o gerador aparece como gargalo (erros `connection reset`, `dropped_iterations`).

### 4.3 Calibração e níveis de carga (`experiments/levels.env`)
A calibração roda **1 pod** com rampa de 0,5 req/s até `*_MAX_RATE` em 5 min e sugere a capacidade **C**. Níveis: baixo ≈ 0,3·C, médio ≈ 0,7 a 1·C, alto ≈ 2,5·C.

| App | Query | C | BAIXO | MEDIO | ALTO | Observações |
|---|---|---|---|---|---|---|
| cpu | `size=200` | **1,12 req/s** (medido) | 0,3 | **0,8** | 2,8 | `MAX_RATE` 3. Com `MAX_RATE` 10 a rampa saturava no 1º minuto e perdia resolução |
| memory | **`mb=32`** | **~11** (medido) | 3,3 | **5,5** | 27 | Com `mb=64`: OOMKilled a ~5,7 req/s. `MAX_RATE` 12 |
| io | `delay_ms=100&file_mb=4` | **40 (adotado)** | 12 | 40 | 100 | **Não saturou** até 150 req/s: C é uma escolha, não uma medição |

- **Por que o médio é 0,8 (cpu) e 5,5 (memory), e não 1,0·C:** o roteiro exige que o Baseline sobreviva ao nível médio. Com a cpu em 1,0 req/s (89% de C) o baseline colapsou no 4º minuto do médio (pod reiniciado por liveness). Em 0,8 ficou estável. Na memory o médio de 8,0 (~0,7·C) **também colapsou** (OOMKilled ainda no médio, 5 reinícios, sem recuperar na descida); com 5,5 (~0,5·C) ficou estável. Lição: em ambas as apps o médio precisa ficar bem abaixo de C, porque a capacidade medida numa rampa gradual não vale para carga sustentada.
- **Por que `mb=32` na memory:** `mb=64` dava OOMKilled antes de a CPU saturar.
- **Por que a io não tem C medido:** a requisição leva ~220 ms, com espera assíncrona (`delay_ms`). A CPU cresce linear (~4,4 m por req/s, 656m a 150 req/s) e só saturaria perto de ~220 req/s, acima do que o gerador entrega.

### 4.4 Perfil de carga de cada rodada
Definido em `loadtest/k6/profile.js`, parametrizável por variáveis de ambiente, com padrões fixados em `experiments/run_k8s_experiment.sh`:

| Fase | Padrão atual | Variável | Roteiro original |
|---|---|---|---|
| Repouso após o reset | 20 s | `REPOUSO` | 60 s |
| Aquecimento (baixo) | 2 min | `AQUEC` | 2 min |
| Médio | 2 min | `MEDIO_MIN` | 5 min |
| Alto | 3 min | `ALTO_MIN` | 5 min |
| Descida (volta ao baixo) | 2 min (**h1: 6 min**) | `DESCIDA` | 10 min |
| VPA: fase `Off` | 2 min | `PRE` | 3 min |
| VPA: ciclos médio+alto | 1 | `REPEAT` | 2 |

- **Origem dos tempos:** são **estimativas**, não medições. Baseiam-se no metrics-server a 60 s, no sync do HPA (15 s), na janela padrão de scale-down do HPA (300 s, por isso a descida do h1 é 6 min) e no recommender do VPA (roda a cada ~1 min). O roteiro original usava os valores da última coluna (~8 h no total). Este perfil reduz para ~3 h 10 min, **por prazo**, e é um "mínimo educacional", não o ideal.
- **Todas as rodadas de um mesmo app devem usar o mesmo perfil** (baseline, h1, h2, v1, v2). Se mudar algum tempo, refaça as rodadas desse app.
- A análise (`plot_k8s.py`) lê os tempos do `meta.env` de cada rodada e corta **todas no mesmo ponto da descida** (`DESCIDA_COMUM_MIN = 2`) para as métricas integradas (`replica_min`, `cpu_reservada_core_min`) e `pct_tempo_acima_slo`.
- **Validação (concluída com a `cpu h2`):** o HPA reativo escalou 1→2 no início do médio e 2→4 no instante em que o alto começou (4 réplicas prontas em ~4 s), sem erros nem reinícios. O perfil de médio 2 min e alto 3 min **é suficiente** para o HPA reagir; a lentidão da h1 é da política, não do perfil. **Manter o perfil.** Texto anterior, para contexto: na `cpu h1` a reação (2→3) chegou quase no fim do alto de 3 min, então a h1 aparece pior no p95 do alto do que o baseline; é coerente com uma política lenta, mas o alto curto acentua isso. A `cpu h2` (reativa) mostra se o HPA reage dentro de médio 2 min e alto 3 min. Confira o `tempo_reacao_s` no `resumo.csv`. Se a reação ficar no fim da janela ou não aparecer, aumente `MEDIO_MIN`/`ALTO_MIN` (por exemplo 3 e 4) **e refaça o baseline** desse app.
- **VPA:** se uma rodada VPA terminar sem nenhuma mudança de request, repita **V1 e V2 do mesmo app** com `REPEAT=2` (ex.: `REPEAT=2 ./experiments/run_k8s_experiment.sh memory v1`).

### 4.5 Políticas (`k8s/autoscaling/`)
HPA: `minReplicas: 1`, `maxReplicas: 4` (nó de 4 cores). H1 é conservadora (sem bloco `behavior`: sobe livre, desce com janela de 300 s); H2 é reativa (sobe sem espera, dobrando a cada 15 s; desce com janela de 60 s, −50% a cada 30 s).

| App | H1 | H2 |
|---|---|---|
| cpu | CPU 70% | CPU 40% + reativo |
| memory | CPU 70% | memória 75% + reativo |
| io | CPU 50% | CPU 30% **e** memória 70% + reativo (HPA fica com a maior) |

VPA: todos com `updatePolicy.minReplicas: 1` (o padrão exige 2 e o VPA não agiria). V1 = `Recreate`, CPU e memória, `RequestsAndLimits`, teto 2 CPU/2Gi. V2 = `InPlaceOrRecreate` (aceito pelo cluster; o updater reconhece o modo), só o recurso dominante (cpu na cpu-app, memória na memory-app e na io-app), `RequestsOnly`, teto 1 CPU/1Gi. Na memory-app, só a V1 eleva o limit e deveria eliminar o OOM.

**HPA e VPA nunca ficam ativos juntos no mesmo workload** (o VPA sobe o request, a utilização percentual cai e o HPA remove réplicas). O orquestrador remove todos os HPA/VPA e checkpoints no início de cada rodada.

### 4.6 Rodadas arquivadas e política de dados
- `results/k8s/cpu/_baseline-medio1.0` (médio 1,0 req/s, colapsou) e `results/k8s/cpu/_baseline-perfil-longo` (médio 0,8, perfil de 22 min, estável): ficam como **histórico**. O prefixo `_` faz o `plot_k8s.py` ignorá-las. Também `memory/calibracao-mb64` (OOM) e `io/calibracao-max30` (sem saturação).
- **O `k6.csv` bruto não é versionado** (`.gitignore`: `results/**/k6.csv`; o da io passou de 48 MB). Fica só no disco de quem rodou. Os 5 `k6.csv` de calibração já estão no histórico do GitHub, e as rodadas novas não sobem. **Consequência:** quem não rodou não consegue regenerar gráficos de rodadas a partir do bruto. Guarde as pastas `results/` completas de cada rodada (zip) até o relatório fechar. Os painéis (`painel.png`), o `k6_summary.json`, o `resumo.csv` e os CSVs do cluster são versionados.

---

## 5. Correções feitas nos scripts (para entender o histórico)

| Problema | Correção |
|---|---|
| `$VM` não funciona no zsh (o texto vira nome de comando) | Função `vm` (§3) |
| O orquestrador travava ao iniciar o coletor: o `&` valia para a cadeia `rm && mkdir && nohup`, o `collect.pid` era gravado antes do `mkdir` e o ssh não retornava | Comandos separados e `pkill -f '[c]ollect_cluster.py'` antes de iniciar |
| `awk printf` no locale pt-BR gravava `CLOCK_OFFSET=0,710` e o `plot_k8s.py` falhava | `LC_ALL=C awk` |
| Perfil fixo em 2/5/5/10 min | Parametrizado (`profile.js`, `run_k8s_experiment.sh` e `plot_k8s.py` leem do `meta.env`) |
| Queda de rede do computador no fim da `io h2`: o SSH final falhou, o coletor ficou rodando e faltaram `events`, `requests_por_pod` e `estado_final` | Recuperação manual (parar o coletor na VM, gerar os arquivos, `tar` para a pasta; ver `results/k8s/io/h2/notas.md`). O `plot_k8s.py` agora analisa só a janela da rodada (+60 s). Usar `caffeinate -i` ao rodar |

**Cuidado:** nunca edite `experiments/run_k8s_experiment.sh` **enquanto uma rodada roda**. O bash lê o script aos poucos e uma edição no lugar pode quebrar a execução.

---

## 6. Rodadas: ordem, comandos, checagens

Ordem (do que mais ensina ao que menos importa; se faltar tempo, pare no fim):

| # | Comando | Duração (aprox.) | Status |
|---|---|---|---|
| 1 | `./experiments/run_k8s_experiment.sh cpu baseline` | ~11 min | **feito** (commit `fbeb1d3`) |
| 2 | `... cpu h1` | ~15 min | **feito** |
| 3 | `... cpu h2` (valida o perfil, ver §4.4) | ~11 min | **feito** |
| 4 | `... memory baseline` | ~11 min | **feito** |
| 5 | `... memory v1` | ~13 min | **feito** |
| 6 | `... memory v2` | ~13 min | **feito** |
| 7 | `... cpu v1` | ~13 min | **feito** |
| 8 | `... cpu v2` | ~13 min | **feito** |
| 9 | `... memory h1` | ~15 min | **feito** |
| 10 | `... memory h2` | ~11 min | **feito** |
| 11 | `... io baseline` | ~11 min | **feito** |
| 12 | `... io h1` | ~15 min | **feito** (sem print salvo) |
| 13 | `... io h2` | ~11 min | **feito** (rede caiu no fim; dados recuperados, ver `notas.md`) |
| 14 | `... io v1` | ~13 min | **feito** |
| 15 | `... io v2` | ~13 min | **feito** |

Total: ~3 h 10 min. Rode sempre da raiz do repositório. Se a pasta `results/k8s/<app>/<cfg>` já existir, o script exige `FORCE=1`.

**O baseline de cada app tem de vir antes das outras configurações do app**: o SLO da análise é 3× o p95 do baseline no aquecimento.

### Depois de cada rodada
1. Conferir a saída final do k6 e a linha `resultados em ...`.
2. `python analysis/plot_k8s.py` e abrir `results/k8s/<app>/<cfg>/painel.png`.
3. **Rodadas com mais de 1 réplica (H):** ver `requests_por_pod.txt`. Se alguma réplica ficou sem requisições, a rodada **não vale** (provável conexão mantida no Load Balancer). A contagem só considera o contêiner atual: reinícios apagam os logs anteriores.
4. Anotar anomalias em `results/k8s/<app>/<cfg>/notas.md` (OOM, timeouts, rede).
5. Commitar só os dados leves: `git add results/k8s/<app> && git commit -m "feat: rodada <app> <cfg>"` (o `k6.csv` é ignorado automaticamente).
6. Tirar o print (§7).

### Durante a rodada (opcional, para os prints)
Num segundo terminal: `vm kubectl -n poi get hpa -w`, `vm kubectl -n poi get vpa -w` ou `vm kubectl -n poi get pods -w`.

---

## 7. Prints

Pasta `prints/`. Já existem: `1-ajustes-manifesto`, `2-metrics-server`, `3-inst-vpa1` (da 5.1), `5-hpa-targets`, `5a-hpa-apply`, `6-vpa-v1-aceito`, `6a-vpa-v1-apply`, `7-vpa-v2-teste`, `8-calibracao-cpu` (+ `-tentativa1`), `9-calibracao-memory` (+ `-mb64`), `10-calibracao-io` (+ `-max30`), `11-baseline-cpu`, `11-baseline-cpu-medio1.0` e `12-hpa-cpu-h1` e `13-hpa-cpu-h2` e `14-baseline-memory` (+ `-medio8`) `15-vpa-memory-v1`, `16-vpa-memory-v2` `17-vpa-cpu-v1` `18-vpa-cpu-v2` `19-hpa-memory-h1` `20-hpa-memory-h2` e `21-baseline-io` e `22-hpa-io-h2-queda-de-rede` `23-vpa-io-v1` e `24-vpa-io-v2`.

**Faltam:**
- Do final de cada rodada (resumo do k6 + `resultados em ...`), um por rodada.
- HPA ao vivo (`get hpa -w` com réplicas subindo) e `describe vpa` com a recomendação preenchida (Figura 4, melhor na memory-app).
- Pod `OOMKilled` (`get pods` + `describe pod`, memory-app, se ocorrer).
- **Horizon (H1 a H7):** instância (flavor, IPs), Load Balancer (listeners 2212/8012/8112/8212, membros ONLINE), grupo de segurança, IP flutuante, topologia de rede, cotas e snapshot da VM (`Projeto → Compute → Instâncias`, `Projeto → Rede → Balanceadores de carga`, etc.). Os menus variam com a versão do Horizon.
- Dica macOS: capturas vão para a Mesa; para a pasta do repo: `defaults write com.apple.screencapture location <pasta>/prints && killall SystemUIServer`.

---

## 8. O que já observamos (para análise e relatório; **confirmar com os dados das rodadas**)

- **cpu-app:** 1 pod aguenta ~1,1 req/s (cada requisição ocupa ~0,93 s de 1 core: GIL). Acima disso a fila cresce e o p95 vira timeout. A saturação derruba a probe de liveness (`/health` não responde) e o pod reinicia.
- **memory-app:** o colapso vem junto de OOMKilled (memória retida + concorrência). Capacidade proporcional a `1/mb`: `mb=64` colapsou a ~5,7 req/s e `mb=32` a ~12. O uso de CPU é ~55m por req/s.
- **io-app:** não satura. O request de CPU é só 100m, então 142% do request já aparece a 30 req/s: o HPA por "% do request" vai escalar mesmo sem saturação (tema para a discussão: métricas de recurso não bastam; faltaria métrica customizada, RPS ou latência, via Prometheus Adapter ou KEDA).
- **Baseline cpu (perfil simples, `results/k8s/cpu/baseline`):** estável em baixo e médio (0,8, 0 falhas), colapsa no alto (2,8: p95 de ~20 s, 3 reinícios por liveness, 75% de erros) e recupera em ~1 min na descida. SLO calculado: 3070 ms. O perfil longo (22 min) deu o mesmo padrão.
- **cpu-h1 (perfil simples, `results/k8s/cpu/h1`):** o HPA escalou 1→2 já no **médio** (a 0,8 req/s a CPU chegou a ~128% do request) e 2→3 só ~2,6 min depois do início do alto, quase no fim dos 3 min. Resultado frente ao baseline: erros 51% (contra 75%), vazão máxima 1,2 req/s (contra 0,8), mas **p95 no alto pior (26 s contra 23 s)**, 4 reinícios e ~16 réplica·min (contra 7). Houve um instante com 0 réplicas prontas (todos os pods fora do ar) no alto. As 3 réplicas receberam requisições (122, 43 e 25 no log do contêiner atual). **Nenhum scale-down foi observado**: com 3 réplicas a 0,3 req/s ao fim dos 6 min de descida, porque a CPU só caiu ~2 min depois do início da descida e a janela é de 300 s (o scale-down viria em ~14,3 min, depois do fim da rodada). Para ver o scale-down da h1, a descida precisaria de ~9 a 10 min; senão registrar como "ainda com 3 réplicas ao fim da rodada".
- **cpu-h2 (perfil simples, `results/k8s/cpu/h2`):** escalou 1→2 no início do médio e 2→4 na entrada do alto. Frente ao baseline e à h1: **0% de erros** (75% e 51%), **0 reinícios** (3 e 4), vazão máxima 3,47 req/s (0,8 e 1,2), p95 no alto 12,3 s (22,7 s e 26,4 s) e p50 de 2,3 s (5,3 s e 9,5 s). Custo: ~27 réplica·min (7 e 16) e 13,5 core·min reservados. Só 2 mudanças de réplicas (h1: 7). As 4 réplicas receberam requisições (139, 231, 156 e 185). **O p95 ainda ficou acima do SLO (3,07 s) durante o alto**, subindo até ~20 s por volta do 6º minuto mesmo com 4 réplicas. Hipótese (não verificada): o atraso de ~1 min até as réplicas ficarem prontas forma fila nos primeiros instantes, e 4 pods mais o sistema disputam os 4 vCPUs do nó.
- **memory baseline (`results/k8s/memory/baseline`, médio 5,5):** médio estável (0 falhas, 5,5 req/s exatos); no alto (27 req/s) o pod leva OOMKilled (~4,4 min), volta em ~30 s e passa a atender só ~3 a 6 req/s dos 27 (erros 64%, 2 reinícios, 282 iterações descartadas); a descida recupera por completo. Com o médio em **8,0** a rodada anterior (`_baseline-medio8`) colapsou ainda no médio, teve 5 OOMKilled e **não recuperou na descida** (o CrashLoopBackOff cresce com os reinícios). Memória medida só chega a ~450 MiB de 640, porque a Metrics API (60 s) perde os picos que causam o OOM.
- **memory v1 (`results/k8s/memory/v1`, VPA Recreate, `PRE=2`, `REPEAT=1`): o VPA agiu, mas piorou o resultado nesta configuração.** Erros 70,4% (baseline 63,9%), vazão máxima 3,8 req/s (baseline 5,8), 4 reinícios (1 OOMKilled + saídas com erro) e 2 despejos pelo VPA (4 eventos `Evict*`). O que aconteceu, pelo `pods.csv` e `vpa.csv`: (1) durante a fase `Off` (2 min a 3,3 req/s) o recommender só viu carga baixa; (2) ao trocar para `Recreate` (t=120 s) o VPA despejou o pod em ~15 s e o recriou com **CPU request 100m (o mínimo) e limit 400m** (a V1 escala o limit na mesma proporção, 4×) e memória 683,5Mi/limit 1708,8Mi; (3) com a CPU limitada a 400m o pod não segurou nem o médio (5,5 req/s), que no baseline passou limpo; (4) a recomendação de memória subiu para 1657,6Mi e o VPA despejou o pod de novo **no início do alto** (limit 4144Mi), com mais indisponibilidade. Ainda ocorreu OOMKilled com limit de 1708Mi (hipótese: com a CPU estrangulada a latência sobe, acumulam-se requisições simultâneas e cada uma aloca `mb=32`). `tempo_reacao_s` = 29 s (da troca para `Recreate` à primeira mudança de request).
- **Lição do VPA para o relatório:** o VPA depende de histórico representativo. Um `PRE` curto a carga baixa gera recomendação de CPU subdimensionada, e o modo `Recreate` paga o custo do despejo no pior momento. Com `REPEAT=1` o VPA não tem 2º ciclo para corrigir. Se o grupo quiser mostrar o VPA "aprendendo", repita **V1 e V2 da memory** com `REPEAT=2` (e/ou `PRE` maior), mantendo o mesmo perfil nas duas; senão registrar como "arranque a frio do VPA" (limitação do perfil curto).
- **memory v2 (`results/k8s/memory/v2`, VPA `InPlaceOrRecreate`, só memória, `RequestsOnly`):** **o redimensionamento in-place funcionou**: aos ~3 min o request de memória foi de 256Mi para **640Mi no mesmo pod, sem reinício** (eventos `ResizeStarted` e `ResizeCompleted` do kubelet; 0 despejos). O VPA recomendava 1024Mi (limite superior do `maxAllowed`), mas o request só chegou a 640Mi porque **o limit continua em 640Mi** (`RequestsOnly`): um request não passa do limit. **O OOM continuou**: 3 OOMKilled no alto (limit inalterado), como previsto. Médio estável (0 falhas). Frente ao baseline e à V1: erros 60,3% (63,9% e 70,4%), vazão máxima 5,73 req/s (5,8 e 3,8), 3 reinícios (2 e 4), 0 despejos (V1: 2), recuperação completa na descida, `tempo_reacao_s` 59 s. CPU request/limit intactos (250m/1000m). A diferença frente ao baseline é pequena (60 contra 64% de erros; mesma ordem de grandeza que a variação entre rodadas), então a V2 praticamente não melhorou nem piorou o baseline; a V1 foi pior por reduzir a CPU e despejar o pod.
- **V1 contra V2 na memory (resposta ao roteiro):** (a) o despejo (V1) tem custo, indisponibilidade em horas ruins, enquanto o in-place (V2) muda o request sem reiniciar; (b) **sem elevar o limit, o OOM continua** (V2); elevar o limit (V1) não bastou porque a CPU recomendada ficou subdimensionada. O mais informativo seria uma V1 com `minAllowed.cpu: 250m` (rodada extra opcional, ~13 min).
- **cpu v1 (`results/k8s/cpu/v1`, VPA Recreate): o VPA reduziu a capacidade abaixo do médio e a rodada colapsou.** Erros 85% (baseline 75%), vazão máxima 0,30 req/s (baseline 0,8), 4 reinícios por liveness, 1 despejo (2 eventos), `tempo_reacao_s` 74 s, request final 296m de CPU. Sequência: na fase `Off` (carga de 0,3 req/s, ~280m de CPU) o recommender fixou o alvo em **296m de CPU**; ao trocar para `Recreate` o VPA recriou o pod (~3,3 min) com **CPU request 296m e limit 592m** (a V1 mantém a proporção 2× do original 500m/1000m) e memória 259,5Mi/519Mi. Como a cpu-app gasta ~0,93 s de 1 core por requisição, um limit de 592m comporta só ~0,64 req/s, **abaixo do médio (0,8 req/s)**; o pod saturou no médio, reiniciou 4 vezes e só se recuperou na descida (a 0,3 req/s). **O alvo do VPA ficou travado em 296m durante toda a rodada**: com o pod estrangulado pelo limit (e em reinícios), o uso medido nunca passou do limit, então o recommender nunca "viu" a demanda real. É a limitação clássica do VPA: o uso é cortado pelo limit e a recomendação não sobe. Mesma causa da `memory v1` (histórico de carga baixa + limit reduzido junto com o request).
- **cpu v2 (`results/k8s/cpu/v2`, VPA `InPlaceOrRecreate`, só CPU, `RequestsOnly`): o VPA não alterou nada e a rodada ficou parecida com o baseline.** O alvo de CPU do recommender ficou entre 296m e 350m, mas o request permaneceu em **500m e o limit em 1000m** (`req_cpu_final_m = 500`, 0 despejos, nenhum evento `Resize*` na cpu-app). Médio estável (0 falhas), colapso no alto com 3 reinícios por liveness e recuperação na descida. Frente ao baseline: erros 71,4% (75,4%), p95 no alto 15,3 s (22,7 s), p50 3,3 s (5,3 s), vazão máxima 0,8 req/s (igual); a diferença é da ordem da variação entre rodadas, **não é efeito do VPA**. Hipótese (não verificada): o updater só age quando o request atual está fora do intervalo `[lowerBound, upperBound]` da recomendação, e 500m ficou dentro dele. Contraste com a V1: a V2 não estrangulou o pod (limit mantido), mas também não ajudou, porque o VPA só dimensiona pelo uso observado e a cpu-app já usa ~1 core no alto (teto do GIL), então escala vertical não resolve.
- **Padrão das V1:** nas duas apps a V1 (`Recreate`, `RequestsAndLimits`, CPU+memória) piorou o baseline por dimensionar pela carga baixa da fase `Off` e reduzir o limit de CPU; a V2 (`RequestsOnly`) não tem esse efeito. Para a `cpu v2` espera-se request de CPU baixo mas **limit mantido em 1000m**, sem estrangulamento (mas o VPA continua sem elevar o request com a carga, pelo mesmo motivo do histórico).
- **memory h1 (`results/k8s/memory/h1`, HPA por CPU a 70%): o HPA por CPU funcionou na memory-app (contrariando a expectativa inicial de "métrica errada").** Escalou 1→2 no início do médio e 2→3 na entrada do alto (`tempo_reacao_s` 5 s) e ficou com 3 réplicas até o fim. **0 reinícios e 0 OOMKilled** (baseline: 2 e 2), erros 51,3% (baseline 63,9%), vazão máxima 7,1 req/s (5,8). Custo: ~21,8 réplica·min (baseline 9,0) e 5,45 core·min reservados (2,26). As 3 réplicas receberam requisições (1484, 769 e 1078). Sem scale-down na descida de 6 min (3 réplicas com a CPU em ~36% do request), como na cpu-h1.
- **O que a memory-h1 deixa sem explicação (pista para o relatório):** mesmo com 3 réplicas saudáveis, no alto (27 req/s) ainda **51% de erros** e só ~5 req/s atendidos, com a CPU por pod baixa (100 a 200m, abaixo do request de 250m) e a memória em ~200Mi. O HPA parou em 3 porque a utilização caiu para 36 a 66% (abaixo do alvo de 70%) **enquanto o serviço continuava falhando**: a CPU não é o sinal do gargalo (hipótese: limite de concorrência por pod ou do caminho Load Balancer/NodePort, não verificado). Mesmo tema "métricas de recurso não bastam", agora na memory-app. O `p95_alto_ms` (279 ms) é só das respostas OK e esconde isso, ler com `erros_pct`.
- **memory h2 (`results/k8s/memory/h2`, HPA por memória a 75%): o HPA por memória ficou cego à carga e não ajudou.** A utilização de memória ficou **plana em 67 a 72% do request** (~175Mi de 256Mi) durante o médio e o alto, **abaixo do alvo de 75%**, então o HPA manteve **1 réplica** quase a rodada inteira; só escalou para 2 já na descida (~8 min), depois de um pico de ~410Mi após os reinícios. Resultado: **4 OOMKilled**, erros 66,7% (baseline 63,9%), 9,0 réplica·min (igual ao baseline), `tempo_reacao_s` 231 s (sem sentido: a 2ª réplica veio depois do alto). **Inverte a hipótese do roteiro** ("H1 escala pela métrica errada, H2 sobe mas não desce"): na memory-app a métrica certa foi a **CPU** (h1: 0 OOM, erros 51%) e a **memória** foi a errada, porque a app retém as arenas e o uso estabiliza num platô independente da taxa de requisições. Memory h1 contra h2 é o melhor exemplo do relatório de que a escolha da métrica decide o resultado.
- **io baseline (`results/k8s/io/baseline`, níveis 12/40/100 req/s): estável em todos os degraus, sem erros nem reinícios.** 0 falhas em 27199 requisições, vazão acompanhando a taxa (100,7 req/s no alto), p50 de ~114 ms e p95 de 233 ms no alto (SLO calculado 376 ms, nunca ultrapassado), 1 réplica o tempo todo. CPU por pod chega a ~540m no alto (**~540% do request de 100m**) e a memória a ~103Mi (de 256Mi). A io-app **não precisa de autoscaling** nesses níveis. Qualquer HPA por CPU vai escalar mesmo assim, porque o request de 100m é pequeno: é o contraste "% do request não é saturação" do relatório. `requests_por_pod` = 27199 no pod único (confere com o k6).
- **io h1 (`results/k8s/io/h1`, HPA por CPU a 50%): o HPA escalou sem necessidade.** Escalou 1→2 já no aquecimento (a 12 req/s a CPU é ~100% do request de 100m, acima do alvo de 50%) e 2→4 no médio, e ficou com **4 réplicas** até o fim (sem scale-down na descida de 6 min). Qualidade de serviço **igual à do baseline**: 0 erros, vazão de 100,7 req/s, p95 no alto 208 ms (233 ms no baseline). **Custo ~3× maior**: 29,2 réplica·min (9,3) e 2,92 core·min reservados (0,93). As 4 réplicas receberam requisições (9110, 8251, 6382 e 6336). É o achado central da io-app: a utilização como % do request (100m, pequeno) indica "saturação" mesmo com a app saudável, e o HPA paga réplicas sem ganho; métricas de recurso não bastam (faltaria RPS ou latência via Prometheus Adapter/KEDA).
- **io h2 (`results/k8s/io/h2`, HPA por CPU 30% e memória 70%): igual à h1, e sem scale-down mesmo 25 min depois.** Escalou 1→3 já no aquecimento (CPU a ~80% do request, alvo 30%) e 3→4 no médio; 4 réplicas até o fim. Serviço igual ao baseline (0 erros no perfil; p95 no alto 155 ms, vazão 100,5 req/s) com **~3,2× o custo**: 30,2 réplica·min (9,3) e 3,02 core·min (0,93). As 4 réplicas receberam requisições (7951, 6781, 6730 e 5525). **O coletor ficou ~30 min depois da rodada e as 4 réplicas continuaram**: a utilização de memória fica em **~79% do request de 128Mi** (~101Mi) mesmo sem carga, **acima do alvo de 70%**, então o HPA pela métrica de memória mantém 4 réplicas indefinidamente, apesar de a CPU cair a ~5%. Com duas métricas o HPA fica com a maior recomendação; o alvo de memória mal calibrado impede o scale-down (custo permanente). Achado a destacar. A rede do computador caiu no fim da rodada (ver `notas.md`): o `erros_pct` de 0,08% vem disso, não da app.
- **io v1 (`results/k8s/io/v1`, VPA Recreate): efeito pequeno, com um custo de despejo.** O VPA despejou o pod uma vez (~3 min, ao trocar de `Off` para `Recreate`) e o recriou com **memória request 250Mi / limit 500Mi** (antes 128Mi / 256Mi) e CPU inalterada (request 100m, que já é o mínimo; limit 1000m). O despejo causou ~25 s sem réplica pronta, **3 requisições falhas** (0,01%) e um pico de p95 de ~10 s no aquecimento; fora isso o serviço ficou igual ao baseline (p95 no alto 230 ms, vazão 100,5 req/s, 0 reinícios). O VPA **aumentou a memória reservada para 250Mi apesar de o uso real ser ~100Mi** (o alvo de memória parece vir do piso do recommender, não do uso), ou seja, sobredimensionou, e o ganho é nulo porque a io-app nunca esteve limitada por memória. Custo do `Recreate` sem benefício: o contraste esperado com a V2 (in-place, sem despejo).
- **io v2 (`results/k8s/io/v2`, VPA `InPlaceOrRecreate`, só memória): o in-place funcionou de novo, sem despejo.** O request de memória foi de 128Mi para 250Mi **no mesmo pod** (`ResizeStarted` e `ResizeCompleted`, 0 reinícios, 0 despejos), com o limit mantido em 256Mi e a CPU intacta. Serviço igual ao baseline: 1 falha em 28587 requisições, p95 no alto 241 ms (233 ms), vazão 100,4 req/s. **Contraste com a V1 na io:** a V1 também chegou a 250Mi de request, mas despejando o pod (~25 s sem réplica, 3 falhas, pico de p95 de ~10 s); a V2 chegou ao mesmo valor sem interrupção. Como nas outras apps, o VPA sobredimensiona (reserva 250Mi para um uso de ~100Mi) sem ganho, porque a io-app nunca esteve limitada por memória.
- **Fechamento dos experimentos (resumo por app):** **cpu**, só o HPA reativo (h2) resolveu (0% de erros, custo ~4× réplica·min); VPA não ajuda (limitada a 1 core pelo GIL; a V1 piora, a V2 não age). **memory**, o HPA por CPU (h1) resolveu o OOM (0 OOMKilled, erros 51%); o HPA por memória (h2) foi cego à carga; a V1 piora (CPU e despejos); a V2 faz resize in-place mas o OOM continua (limit mantido). **io**, o baseline já dá conta, os HPAs escalam sem necessidade (~3× o custo, e a h2 nunca desce por causa da memória a 79% do request) e o VPA só sobredimensiona (V1 com despejo, V2 sem).
- **Contagem de despejos:** o `despejos` do `resumo.csv` conta eventos (`EvictedByVPA` e `EvictedPod` por pod), então 2 despejos aparecem como 4.
- **Armadilha do p95 no alto da memory (437 ms, "melhor" que a cpu):** o `p95_alto_ms` só considera respostas OK, e na memory o pod responde rápido ao pouco que atende (os ~75% restantes viram falha e ficam fora). O número parece bom e esconde o colapso. **Sempre ler junto com `erros_pct` e a vazão.**
- **Scale-down não observado em nenhuma HPA da cpu:** na h2 a CPU caiu ~8,7 min, a janela é de 60 s e a rodada terminou em ~9,5 min com 4 réplicas; na h1, idem (janela de 300 s). Para ver o scale-down seria preciso descida de ~4 min (h2) e ~10 min (h1). A análise corta todas as rodadas em 2 min de descida para as métricas, então alongar a descida só nas rodadas HPA não quebra a comparação (custo: +2 a 4 min por rodada). Hoje registrar como "réplicas mantidas ao fim da rodada".
- **`pct_tempo_acima_slo` não serve para ranquear:** baseline 12,8%, h1 34,5%, h2 32,8%. O baseline parece "melhor" só porque as janelas em que ele ficou fora do ar (sem resposta OK) não entram na conta. Compare por `erros_pct`, p95/p50 no alto e vazão.
- **Cuidado com `tempo_reacao_s` (155 s na h1; 4 s na h2):** o script mede da entrada no alto até a 1ª réplica nova pronta *em relação às réplicas daquele instante*. Como o HPA já tinha escalado para 2 no médio, os 155 s são do passo 2→3, não da 1ª reação. Interprete olhando o `painel.png` (réplicas desejadas contra prontas).
- **HPA de memory por CPU (memory-h1):** o request de CPU da memory-app é 250m e a CPU chega a ~265% do request sob carga, então ao contrário do esperado inicialmente o H1 deve escalar. Confirmar nos dados.

---

## 9. Limitações a declarar no relatório

- **Uma rodada por cenário** (sem repetição estatística): ruído de rede entre o computador local e o Load Balancer.
- **Perfil de carga encurtado por prazo** (médio 2 min, alto 3 min, descida 2 min) e tempos escolhidos por estimativa.
- **Gerador de carga limitado a ~100 req/s** (io): o C da io é de referência, não medido.
- **Resolução da Metrics API de 60 s:** gráficos de uso em degraus, reação de HPA/VPA com granularidade de ~1 min.
- **Nó único de 4 vCPUs:** limita `maxReplicas` a 4 e a vazão da cpu-app a cerca de 4 cores.
- **`pct_tempo_acima_slo` está subestimado:** janelas de 10 s sem resposta OK (serviço fora do ar) ficam fora da conta. Usar também `erros_pct` e o tempo com vazão zero.
- **`erros_pct` considera a rodada inteira**, então a descida mais longa da h1 dilui levemente a porcentagem em relação às outras.
- **`requests_por_pod.txt`** perde a contagem após reinícios.
- **O modo `InPlaceOrRecreate` foi aceito e reconhecido pelo updater**, mas só as rodadas V2 provam se o redimensionamento in-place ocorre de fato.

---

## 10. Pendências além das rodadas

- Relatório (docx) da 5.2: o rascunho da colega **não está no repositório**; peça-o. O `.docx`/`.pdf` presentes na raiz são da 5.1.
- Seção "Metodologia" no `README.md` (pode resumir os §4 e §9 deste arquivo).
- Gráficos finais (`python analysis/plot_k8s.py`): `painel_hpa.png` (Gráficos 1, 3, 5), `painel_vpa.png` (Gráficos 2, 4, 6), `comparativo.png` (Gráfico 7), `resumo.csv` (tabelas).
- Perguntas que a análise deve responder: qual mecanismo serve a cada perfil de recurso; H2 contra H1 (a queda de latência compensa o custo e a oscilação?); V1 contra V2 (custo do despejo; sem elevar o limit o OOM continua?); limites do nó único e do GIL; por que métricas de recurso não bastam para a io-app. **Hipóteses só entram como conclusão se os dados confirmarem.**
- Demonstração em sala (~10 min), formulário e ensaio.
- Commitar e enviar (`git push`) os resultados de cada app ao terminar.

---

## 11. Arquivos importantes

```
k8s/10-cpu-app.yaml, 20-memory-app.yaml, 30-io-app.yaml    manifestos (cpu 500m; io Parallel)
k8s/autoscaling/hpa/{cpu,memory,io}-{h1,h2}.yaml            políticas HPA
k8s/autoscaling/vpa/{cpu,memory,io}-{v1,v2}.yaml            políticas VPA
scripts/install-vpa.sh                                       instalação do VPA (já feita)
loadtest/k6/profile.js, calibracao.js                        perfil de carga e rampa de calibração
experiments/levels.env                                       níveis de carga e acesso à VM
experiments/run_k8s_experiment.sh                             orquestra uma rodada
experiments/collect_cluster.py                                coletor de métricas (roda na VM)
analysis/plot_k8s.py                                          gráficos e resumo.csv
results/k8s/<app>/<cfg>/                                      dados e painéis de cada rodada
```
