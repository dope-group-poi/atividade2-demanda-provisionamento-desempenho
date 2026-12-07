// rampa crescente de taxa sobre o Baseline capacidade C de um pod, isto e, a taxa a partir da qual o p95 dispara ou surgem erros.
import http from 'k6/http';

const MIN = Number(__ENV.MIN_RATE || 0.5);
const MAX = Number(__ENV.MAX_RATE);
if (!(MAX > MIN)) throw new Error('defina MAX_RATE (req/s) maior que MIN_RATE');

export const options = {
  noConnectionReuse: true,
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    rampa: {
      executor: 'ramping-arrival-rate',
      startRate: Math.round(MIN * 10),
      timeUnit: '10s',
      preAllocatedVUs: 50,
      maxVUs: Number(__ENV.MAX_VUS || 1000),
      stages: [
        { target: Math.round(MAX * 10), duration: `${Number(__ENV.MINUTOS || 5)}m` },
        { target: Math.round(MAX * 10), duration: '30s' },
      ],
    },
  },
};

export default function () {
  http.get(`${__ENV.BASE_URL}/work?${__ENV.QUERY}`, { timeout: '30s' });
}
