import { Alert, Loader } from '@gravity-ui/uikit';

import { ApiError } from '../api/client';

export function Loading() {
  return (
    <div className="gk-center" aria-busy="true">
      <Loader size="m" />
    </div>
  );
}

export function ErrorAlert({ error }: { error: unknown }) {
  const message = error instanceof ApiError ? error.message : 'Something went wrong.';
  const traceId = error instanceof ApiError ? error.traceId : undefined;
  return (
    <Alert
      theme="danger"
      title={message}
      message={traceId ? `Trace ID: ${traceId}` : 'Please try again later.'}
    />
  );
}
