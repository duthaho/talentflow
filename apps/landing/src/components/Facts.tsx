import { messages as m } from "@/messages";

export function Facts() {
  return (
    <section className="facts section" aria-label={m.facts.label}>
      <ul className="facts__list">
        {m.facts.items.map((item) => (
          <li key={item.label}>
            <span className="facts__num">{item.value}</span>
            <span className="facts__label">{item.label}</span>
          </li>
        ))}
      </ul>
      <p className="facts__note">{m.facts.note}</p>
    </section>
  );
}
