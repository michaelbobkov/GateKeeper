import { Chart, type ChartData } from '@gravity-ui/charts';

import type { Build } from '../api/schemas';
import { GATES } from '../format';

const GATE_LINE = { color: 'var(--g-color-line-danger)', width: 1, dashStyle: 'Dash' } as const;
// Markers keep single builds visible (a line needs two points).
const MARKER = { enabled: true, radius: 3 } as const;

/** Pylint score (left axis, 0-10) and coverage (right axis, 0-100) per build, with the gate lines. */
export default function TrendChart({ builds }: { builds: Build[] }) {
  const data: ChartData = {
    series: {
      data: [
        {
          type: 'line',
          name: 'Pylint score',
          yAxis: 0,
          marker: MARKER,
          data: builds.map((b, index) => ({ x: index, y: b.pylint_score })),
        },
        {
          type: 'line',
          name: 'Coverage %',
          yAxis: 1,
          marker: MARKER,
          data: builds.map((b, index) => ({ x: index, y: b.coverage })),
        },
      ],
    },
    xAxis: {
      type: 'category',
      categories: builds.map((b) => `PS${String(b.patchset)} #${b.id}`),
    },
    yAxis: [
      { min: 0, max: 10, title: { text: 'Pylint' }, plotLines: [{ value: GATES.pylint, ...GATE_LINE }] },
      {
        min: 0,
        max: 100,
        position: 'right',
        title: { text: 'Coverage %' },
        plotLines: [{ value: GATES.coverage, ...GATE_LINE }],
      },
    ],
    legend: { enabled: true },
  };

  return (
    <div className="gk-chart" role="img" aria-label="Pylint score and coverage per build">
      <Chart data={data} />
    </div>
  );
}
