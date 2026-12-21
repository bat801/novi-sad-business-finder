/* Test double for maplibre-gl used by Vitest/jsdom tests only. */
import { vi } from "vitest";

type Listener = (event?: any) => void;

interface ListenerEntry {
  layerId?: string;
  handler: Listener;
  once?: boolean;
}

export class MockSource {
  readonly id: string;
  readonly spec: Record<string, any>;
  data: any;
  setData = vi.fn((data: any) => {
    this.data = data;
  });
  getClusterExpansionZoom = vi.fn(async (_clusterId: number) => {
    return MockMap.clusterExpansionZoom;
  });

  constructor(id: string, spec: Record<string, any>) {
    this.id = id;
    this.spec = spec;
    this.data = spec.data;
  }
}

export class MockNavigationControl {
  readonly options: unknown;
  constructor(options?: unknown) {
    this.options = options;
  }
}

export class MockAttributionControl {
  readonly options: unknown;
  constructor(options?: unknown) {
    this.options = options;
  }
}

export class MockMap {
  static autoLoad = true;
  static clusterExpansionZoom = 15;

  readonly options: Record<string, any>;
  readonly container: HTMLElement | null;
  readonly sources: Record<string, MockSource> = {};
  readonly layers: Array<Record<string, any>> = [];
  readonly controls: Array<{ control: unknown; position?: string }> = [];
  readonly canvas = { style: { cursor: "" } as CSSStyleDeclaration };
  zoom: number;
  center: [number, number];
  loadedFlag = false;
  private loadEmitted = false;
  private readonly listeners = new Map<string, ListenerEntry[]>();

  project = vi.fn((_lngLat: [number, number]) => ({ x: 240, y: 180 }));
  fitBounds = vi.fn((_bounds: unknown, _options?: unknown) => this);
  easeTo = vi.fn((options: { center?: [number, number]; zoom?: number }) => {
    if (options.center) {
      this.center = options.center;
    }
    if (typeof options.zoom === "number") {
      this.zoom = options.zoom;
    }
    return this;
  });
  queryRenderedFeatures = vi.fn((_geometry?: unknown, _options?: unknown): any[] => []);
  querySourceFeatures = vi.fn((_sourceId?: unknown, _parameters?: unknown): any[] => []);
  resize = vi.fn();
  remove = vi.fn();

  constructor(options: Record<string, any>) {
    this.options = options;
    this.container = (options.container as HTMLElement | null) ?? null;
    this.zoom = typeof options.zoom === "number" ? options.zoom : 12;
    this.center = Array.isArray(options.center)
      ? [Number(options.center[0]), Number(options.center[1])]
      : [0, 0];
    mockMaps.push(this);
  }

  on(event: string, layerOrHandler: string | Listener, maybeHandler?: Listener): this {
    const entry: ListenerEntry =
      typeof layerOrHandler === "string"
        ? { layerId: layerOrHandler, handler: maybeHandler as Listener }
        : { handler: layerOrHandler };
    const list = this.listeners.get(event) ?? [];
    list.push(entry);
    this.listeners.set(event, list);
    if (event === "load" && MockMap.autoLoad && !this.loadEmitted) {
      this.loadEmitted = true;
      entry.handler();
    }
    return this;
  }

  once(event: string, layerOrHandler: string | Listener, maybeHandler?: Listener): this {
    const entry: ListenerEntry =
      typeof layerOrHandler === "string"
        ? { layerId: layerOrHandler, handler: maybeHandler as Listener, once: true }
        : { handler: layerOrHandler, once: true };
    const list = this.listeners.get(event) ?? [];
    list.push(entry);
    this.listeners.set(event, list);
    if (event === "load" && MockMap.autoLoad && !this.loadEmitted) {
      this.loadEmitted = true;
      entry.handler();
    }
    return this;
  }

  off(event: string, _layerOrHandler?: string | Listener, _maybeHandler?: Listener): this {
    if (!_layerOrHandler) {
      this.listeners.delete(event);
    }
    return this;
  }

  emit(event: string, eventObject?: any): void {
    if (event === "load") {
      this.loadEmitted = true;
      this.loadedFlag = true;
    }
    const listeners = [...(this.listeners.get(event) ?? [])];
    for (const entry of listeners) {
      if (entry.layerId !== undefined) {
        continue;
      }
      entry.handler(eventObject);
      if (entry.once) {
        this.removeListener(event, entry);
      }
    }
  }

  emitLayer(event: string, layerId: string, eventObject?: any): void {
    const listeners = [...(this.listeners.get(event) ?? [])];
    for (const entry of listeners) {
      if (entry.layerId !== layerId) {
        continue;
      }
      entry.handler(eventObject);
      if (entry.once) {
        this.removeListener(event, entry);
      }
    }
  }

  private removeListener(event: string, entry: ListenerEntry): void {
    const remaining = (this.listeners.get(event) ?? []).filter((item) => item !== entry);
    this.listeners.set(event, remaining);
  }

  addControl(control: unknown, position?: string): this {
    this.controls.push({ control, position });
    return this;
  }

  removeControl(_control: unknown): this {
    return this;
  }

  addSource(id: string, spec: Record<string, any>): MockSource {
    const source = new MockSource(id, spec);
    this.sources[id] = source;
    return source;
  }

  getSource(id: string): MockSource | undefined {
    return this.sources[id];
  }

  addLayer(layer: Record<string, any>, _beforeId?: string): this {
    this.layers.push(layer);
    return this;
  }

  getLayer(id: string): Record<string, any> | undefined {
    return this.layers.find((layer) => layer.id === id);
  }

  setFilter(layerId: string, filter: unknown): this {
    const layer = this.getLayer(layerId);
    if (layer) {
      layer.filter = filter;
    }
    return this;
  }

  setPaintProperty(layerId: string, name: string, value: unknown): this {
    const layer = this.getLayer(layerId);
    if (layer) {
      layer.paint = { ...(layer.paint ?? {}), [name]: value };
    }
    return this;
  }

  setLayoutProperty(layerId: string, name: string, value: unknown): this {
    const layer = this.getLayer(layerId);
    if (layer) {
      layer.layout = { ...(layer.layout ?? {}), [name]: value };
    }
    return this;
  }

  getFilter(layerId: string): unknown {
    return this.getLayer(layerId)?.filter;
  }

  getZoom(): number {
    return this.zoom;
  }

  getCenter(): { lng: number; lat: number } {
    return { lng: this.center[0], lat: this.center[1] };
  }

  getCanvas(): HTMLCanvasElement {
    return this.canvas as unknown as HTMLCanvasElement;
  }

  loaded(): boolean {
    return true;
  }
}

export const mockMaps: MockMap[] = [];

export function lastMap(): MockMap {
  if (mockMaps.length === 0) {
    throw new Error("No MockMap instance was created");
  }
  return mockMaps[mockMaps.length - 1];
}

export function resetMapMock(): void {
  mockMaps.length = 0;
  MockMap.autoLoad = true;
  MockMap.clusterExpansionZoom = 15;
}

// Named exports matching the subset of maplibre-gl used by MapView.
export {
  MockMap as Map,
  MockNavigationControl as NavigationControl,
  MockAttributionControl as AttributionControl,
};

export default {
  Map: MockMap,
  NavigationControl: MockNavigationControl,
  AttributionControl: MockAttributionControl,
};
