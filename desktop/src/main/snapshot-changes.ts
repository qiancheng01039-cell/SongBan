import { isDeepStrictEqual } from "node:util";
import type { HealthSnapshot } from "../shared/contracts";

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function id(value: unknown): string | undefined {
  return isObject(value) && typeof value.id === "string" ? value.id : undefined;
}

function merge(base: unknown, proposed: unknown, current: unknown): unknown {
  if (isDeepStrictEqual(base, proposed)) return current;
  if (isDeepStrictEqual(base, current)) return proposed;
  if (Array.isArray(base) && Array.isArray(proposed) && Array.isArray(current) && [...base, ...proposed, ...current].every(id)) {
    const before = new Map(base.map(item => [id(item), item]));
    const changes = new Map(proposed.map(item => [id(item), item]));
    const existing = new Set(current.map(id));
    return [
      ...current.map(item => merge(before.get(id(item)), changes.get(id(item)), item)).filter(item => item !== undefined),
      ...proposed.filter(item => !before.has(id(item)) && !existing.has(id(item)))
    ];
  }
  if (isObject(base) && isObject(proposed) && isObject(current)) {
    const result = { ...current };
    for (const key of new Set([...Object.keys(base), ...Object.keys(proposed)])) {
      if (key === "__proto__" || key === "constructor" || key === "prototype") continue;
      const value = merge(base[key], proposed[key], current[key]);
      if (value === undefined) delete result[key];
      else result[key] = value;
    }
    return result;
  }
  return current;
}

export function mergeSnapshot(base: HealthSnapshot, proposed: HealthSnapshot, current: HealthSnapshot): HealthSnapshot {
  return merge(base, proposed, current) as HealthSnapshot;
}
