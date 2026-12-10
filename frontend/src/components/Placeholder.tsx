/** Temporary page used only while a feature module is under construction. */
export function Placeholder({ name }: { name: string }) {
  return <p className="text-sm text-mute">{name} — not implemented yet.</p>;
}
