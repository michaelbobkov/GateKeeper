import { Label } from '@gravity-ui/uikit';

import type { Build } from '../api/schemas';

export function StatusLabel({ status }: { status: Build['status'] }) {
  return <Label theme={status === 'passed' ? 'success' : 'danger'}>{status}</Label>;
}
