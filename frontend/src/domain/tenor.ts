const units: Record<string, string> = { d: 'дн.', m: 'мес.', y: 'г.' };

export function tenorLabel(label: string) {
  const part = /^(\d+(?:\.\d+)?)([dmy])$/.exec(label);
  return part?.[1] && part[2] ? `${part[1].replace('.', ',')}\u00a0${units[part[2]]}` : label;
}
