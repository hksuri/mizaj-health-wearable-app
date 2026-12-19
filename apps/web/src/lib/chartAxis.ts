const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatChartTick(value: string | number): string {
  const text = String(value);
  const match = ISO_DATE.exec(text);
  if (!match) return text;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function chartTickBudget(width: number, pointCount: number): number {
  const maxTicks = width < 420 ? 4 : width < 720 ? 6 : 7;
  return Math.max(2, Math.min(maxTicks, pointCount));
}

export function pickTickValues<T>(values: T[], budget: number): T[] {
  if (values.length <= budget) return values;
  const last = values.length - 1;
  const picked: T[] = [];
  for (let i = 0; i < budget; i++) {
    const index = Math.round((i * last) / (budget - 1));
    const value = values[index];
    if (picked[picked.length - 1] !== value) picked.push(value);
  }
  return picked;
}
