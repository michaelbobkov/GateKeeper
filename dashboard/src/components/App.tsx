import { Tab, TabList, Text } from '@gravity-ui/uikit';

import type { ApiClient } from '../api/client';
import { useUrlState } from '../hooks/useUrlState';
import { ChangeDetail } from './ChangeDetail';
import { ChangesView } from './ChangesView';
import { FlakyView } from './FlakyView';

export function App({ api }: { api: ApiClient }) {
  const [state, setState] = useUrlState();

  return (
    <div className="gk-page">
      <header className="gk-header">
        <Text variant="header-1" as="h1">
          GateKeeper
        </Text>
        <Text color="secondary">Code quality per Gerrit change</Text>
      </header>
      <TabList
        value={state.view}
        onUpdate={(view) =>
          setState(view === 'flaky' ? { view: 'flaky' } : { view: 'changes', change: null })
        }
      >
        <Tab value="changes">Changes</Tab>
        <Tab value="flaky">Flaky tests</Tab>
      </TabList>
      <main className="gk-main">
        {state.view === 'flaky' ? <FlakyView api={api} /> : null}
        {state.view === 'changes' && state.change ? (
          <ChangeDetail
            api={api}
            changeId={state.change}
            onBack={() => setState({ view: 'changes', change: null })}
          />
        ) : null}
        {state.view === 'changes' && !state.change ? (
          <ChangesView api={api} onSelect={(change) => setState({ view: 'changes', change })} />
        ) : null}
      </main>
    </div>
  );
}
