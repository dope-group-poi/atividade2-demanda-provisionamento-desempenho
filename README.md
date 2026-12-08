# Demanda, Provisionamento e Desempenho

> **Atividade 5.2 (HPA e VPA):** estado, decisões, preparação de outro computador e passo a passo das rodadas em [`atividade-5.2-HANDOFF.md`](atividade-5.2-HANDOFF.md).

## Aplicacoes

| App                                   | Perfil       | Porta | `/work` (demanda)                  |
| ------------------------------------- | ------------ | ----- | ---------------------------------- |
| [cpu_app](apps/cpu_app/main.py)       | CPU-bound    | 8001  | `?size=` (matriz NxN, mult. pura)  |
| [memory_app](apps/memory_app/main.py) | Memory-bound | 8002  | `?mb=` (MB alocados em NumPy)      |
| [io_app](apps/io_app/main.py)         | IO-bound     | 8003  | `?delay_ms=` e `?file_mb=` (async) |

- `/stats` retorna CPU do processo, CPU do sistema, RSS e load average.

## Execução local

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python apps/cpu_app/main.py
python apps/memory_app/main.py
python apps/io_app/main.py

curl "http://localhost:8001/work?size=150"
```

## Experimentos

1. Para cada cenario de provisionamento:

   ```bash
   APP=cpu URL=http://localhost:8001 SCENARIO=c1_1vcpu_1gb \
     ./experiments/run_scenarios.sh
   ```

   Os CSVs vao para `results/<app>/` (resumo + series temporais).

2. Geração de graficos:

   ```bash
   python analysis/plot.py --results results/cpu
   ```

## Atividade 5.2: HPA e VPA no Kubernetes

```bash
./experiments/run_k8s_experiment.sh cpu calibracao      # uma vez por aplicação
./experiments/run_k8s_experiment.sh cpu h1              # uma rodada (baseline|h1|h2|v1|v2)
python analysis/plot_k8s.py                             # painéis, resumo.csv e comparativo.png
```

## Estrutura

```
apps/            # as tres aplicacoes backend
loadtest/        # gerador de carga + coletor de metricas (um nivel por chamada)
experiments/     # orquestrador: varredura demanda x concorrencia por cenario
analysis/        # geracao de graficos a partir dos CSVs
deploy/          # systemd + env + roteiro de deploy/provisionamento na VM
k8s/             # manifestos Kubernetes; k8s/autoscaling/ com as politicas HPA e VPA
scripts/         # instalacao do VPA
docs/            # roteiro da atividade 5.2
results/         # saida dos experimentos (CSVs e figuras)
```
