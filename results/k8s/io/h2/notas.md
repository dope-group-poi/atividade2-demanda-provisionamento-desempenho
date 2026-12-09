# io h2: queda de rede do computador durante a rodada

- A carga do k6 rodou normalmente de 0 a ~9 min (aquecimento, médio, alto e a maior parte da descida), sem falhas.
- Depois de ~555 s o computador que gera a carga ficou sem rede em três intervalos (88 s, 178 s e 223 s). O k6 registrou 200 erros `network is unreachable` e a rodada durou 17,7 min em vez de ~9,5.
- Por causa disso o `finish()` do orquestrador não conseguiu usar o SSH: o coletor ficou rodando na VM e `events.*`, `requests_por_pod.txt` e `estado_final.txt` não foram gerados.
- **Recuperação:** parei o coletor na VM (`/tmp/rodada-io-h2`), gerei os arquivos que faltavam (`kubectl get events`, contagem por pod, estado final) e copiei tudo para esta pasta. Os dados do cluster (`pods.csv`, `hpa.csv`) cobrem a rodada e também ~25 min depois do fim (evidência de que o HPA não faz scale-down: ver HANDOFF).
- O `plot_k8s.py` passou a analisar só a janela da rodada (+60 s), descartando falhas de rede e dados do coletor posteriores. O `erros_pct` de 0,08% restante vem do início da queda de rede.
- Para evitar nas próximas: rodar com `caffeinate -i ./experiments/run_k8s_experiment.sh ...` (impede o Mac de dormir) e conferir a rede antes de começar.
