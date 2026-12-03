import { ThemeProvider } from '@gravity-ui/uikit';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError } from '../src/api/client';
import { App } from '../src/components/App';
import { ChangeDetail } from '../src/components/ChangeDetail';
import { ChangesView } from '../src/components/ChangesView';
import { FlakyView } from '../src/components/FlakyView';
import { CHANGE_A, CHANGE_B, build, changePage, fakeApi } from './fixtures';

vi.mock('../src/components/TrendChart', () => ({
  default: ({ builds }: { builds: unknown[] }) => <div data-testid="trend-chart">{builds.length} points</div>,
}));

function renderWithTheme(ui: ReactElement) {
  return render(<ThemeProvider theme="light">{ui}</ThemeProvider>);
}

afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '/');
});

describe('ChangesView', () => {
  // UNIT-D3
  it('shows one row per change with status, score, coverage and tests', async () => {
    const onSelect = vi.fn();
    renderWithTheme(<ChangesView api={fakeApi()} onSelect={onSelect} />);

    const rowA = (await screen.findByText(CHANGE_A.slice(0, 9))).closest('tr');
    const rowB = screen.getByText(CHANGE_B.slice(0, 9)).closest('tr');
    expect(rowA).not.toBeNull();
    expect(rowB).not.toBeNull();
    expect(within(rowA as HTMLElement).getByText('passed')).toBeInTheDocument();
    expect(within(rowA as HTMLElement).getByText('9.50')).toBeInTheDocument();
    expect(within(rowA as HTMLElement).getByText('85.3 %')).toBeInTheDocument();
    expect(within(rowB as HTMLElement).getByText('failed')).toBeInTheDocument();
    expect(within(rowB as HTMLElement).getByText('—')).toBeInTheDocument();
    expect(within(rowB as HTMLElement).getByText('3 / 2 / 1')).toBeInTheDocument();

    fireEvent.click(rowA as HTMLElement);
    expect(onSelect).toHaveBeenCalledWith(CHANGE_A);
  });

  it('loads the next page with the cursor', async () => {
    const listChanges = vi
      .fn()
      .mockResolvedValueOnce({ items: [changePage.items[0]], next_cursor: 'CUR' })
      .mockResolvedValueOnce({ items: [changePage.items[1]], next_cursor: null });
    renderWithTheme(<ChangesView api={fakeApi({ listChanges })} onSelect={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: /load more/i }));
    expect(await screen.findByText(CHANGE_B.slice(0, 9))).toBeInTheDocument();
    expect(listChanges).toHaveBeenLastCalledWith({ limit: 20, cursor: 'CUR' });
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull();
  });

  it('shows an empty state', async () => {
    const listChanges = vi.fn().mockResolvedValue({ items: [], next_cursor: null });
    renderWithTheme(<ChangesView api={fakeApi({ listChanges })} onSelect={vi.fn()} />);
    expect(await screen.findByText(/no builds yet/i)).toBeInTheDocument();
  });
});

describe('ChangeDetail', () => {
  // UNIT-D4
  it('shows the trend chart, gate thresholds and the builds table', async () => {
    renderWithTheme(<ChangeDetail api={fakeApi()} changeId={CHANGE_A} onBack={vi.fn()} />);
    expect(await screen.findByTestId('trend-chart')).toHaveTextContent('2 points');
    expect(screen.getByText(/pylint ≥ 9\.0/i)).toBeInTheDocument();
    expect(screen.getByText(/coverage ≥ 80 %/i)).toBeInTheDocument();
    expect(screen.getByText('8.50')).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(3); // header + 2 builds
  });

  it('shows the API error with its trace id', async () => {
    const changeBuilds = vi.fn().mockRejectedValue(new ApiError(404, 'Not Found', 'trace-42'));
    renderWithTheme(<ChangeDetail api={fakeApi({ changeBuilds })} changeId={CHANGE_A} onBack={vi.fn()} />);
    expect(await screen.findByText(/not found/i)).toBeInTheDocument();
    expect(screen.getByText(/trace-42/)).toBeInTheDocument();
  });

  it('goes back', async () => {
    const onBack = vi.fn();
    renderWithTheme(<ChangeDetail api={fakeApi()} changeId={CHANGE_A} onBack={onBack} />);
    fireEvent.click(await screen.findByRole('button', { name: /all changes/i }));
    expect(onBack).toHaveBeenCalled();
  });
});

describe('FlakyView', () => {
  // UNIT-D5
  it('lists flaky tests', async () => {
    renderWithTheme(<FlakyView api={fakeApi()} />);
    expect(await screen.findByText('tests.unit.test_x::test_sometimes')).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
    expect(screen.getByText(/last 30 days/i)).toBeInTheDocument();
  });

  it('shows an empty state', async () => {
    const flakyTests = vi.fn().mockResolvedValue({ window_days: 30, items: [] });
    renderWithTheme(<FlakyView api={fakeApi({ flakyTests })} />);
    expect(await screen.findByText(/no flaky tests/i)).toBeInTheDocument();
  });
});

describe('App navigation', () => {
  it('switches views and keeps state in the URL', async () => {
    renderWithTheme(<App api={fakeApi()} />);
    fireEvent.click(await screen.findByText(CHANGE_A.slice(0, 9)));
    expect(await screen.findByTestId('trend-chart')).toBeInTheDocument();
    expect(window.location.search).toBe(`?change=${CHANGE_A}`);

    fireEvent.click(screen.getByRole('tab', { name: /flaky tests/i }));
    expect(await screen.findByText('tests.unit.test_x::test_sometimes')).toBeInTheDocument();
    expect(window.location.search).toBe('?view=flaky');
  });

  it('opens a change from the URL and ignores invalid ids', async () => {
    window.history.replaceState(null, '', `/?change=${CHANGE_A}`);
    const changeBuilds = vi.fn().mockResolvedValue({ change_id: CHANGE_A, items: [build()] });
    renderWithTheme(<App api={fakeApi({ changeBuilds })} />);
    expect(await screen.findByTestId('trend-chart')).toBeInTheDocument();
    cleanup();

    window.history.replaceState(null, '', '/?change=<script>');
    renderWithTheme(<App api={fakeApi()} />);
    expect(await screen.findByText(CHANGE_A.slice(0, 9))).toBeInTheDocument();
  });
});
