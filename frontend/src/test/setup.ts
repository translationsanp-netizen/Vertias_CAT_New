import "@testing-library/jest-dom";

// Polyfill ResizeObserver for @tanstack/react-virtual in jsdom
class ResizeObserverPolyfill {
  observe() {}
  unobserve() {}
  disconnect() {}
}

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = ResizeObserverPolyfill as unknown as typeof ResizeObserver;
}

if (typeof URL.createObjectURL !== "function") {
  let blobSeq = 0;
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    writable: true,
    value: (_obj: Blob | MediaSource) => `blob:http://localhost/tmu-cat-${++blobSeq}`,
  });
}

if (typeof URL.revokeObjectURL !== "function") {
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    writable: true,
    value: (_url: string) => {},
  });
}
