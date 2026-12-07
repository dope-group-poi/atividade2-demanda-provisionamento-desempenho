// perfil de carga de uma rodada (taxa de chegada aberta)
import http from 'k6/http';

const B = Math.round(Number(__ENV.BAIXO) * 10);
const M = Math.round(Number(__ENV.MEDIO) * 10);
const A = Math.round(Number(__ENV.ALTO) * 10);
const PRE = Number(__ENV.PRE || 0);
const RAMP = '10s';

if (!(B > 0 && M > 0 && A > 0)) {
  throw new Error('defina BAIXO, MEDIO e ALTO (req/s) a partir da calibracao');
}

const stages = [];
if (PRE > 0) stages.push({ target: B, duration: `${PRE}m` });
stages.push({ target: B, duration: '2m' });
for (let i = 0; i < Number(__ENV.REPEAT || 1); i++) {
  stages.push({ target: M, duration: RAMP }, { target: M, duration: '5m' });
  stages.push({ target: A, duration: RAMP }, { target: A, duration: '5m' });
}
stages.push({ target: B, duration: RAMP }, { target: B, duration: '10m' });

export const options = {
  noConnectionReuse: true,
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    perfil: {
      executor: 'ramping-arrival-rate',
      startRate: B,
      timeUnit: '10s',
      preAllocatedVUs: 50,
      maxVUs: Number(__ENV.MAX_VUS || 1000),
      stages,
    },
  },
};

export default function () {
  http.get(`${__ENV.BASE_URL}/work?${__ENV.QUERY}`, { timeout: '30s' });
}
