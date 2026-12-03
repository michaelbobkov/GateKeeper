import '@testing-library/jest-dom/vitest';

// jsdom has no layout engine and no ResizeObserver; Gravity UI components observe their size. Test-only stub.
class ResizeObserverStub {
  observe(): void {
    // no layout in jsdom
  }
  unobserve(): void {
    // no layout in jsdom
  }
  disconnect(): void {
    // no layout in jsdom
  }
}
globalThis.ResizeObserver = ResizeObserverStub;
