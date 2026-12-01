import { messages as m } from "@/messages";

import { type ScreenName, Shot } from "./Shot";

const SHEETS: { name: ScreenName & keyof typeof m.product.screens; sizes: string }[] = [
  { name: "board", sizes: "(min-width: 900px) 60vw, 100vw" },
  { name: "offers", sizes: "(min-width: 900px) 30vw, 100vw" },
  { name: "candidate", sizes: "(min-width: 900px) 30vw, 100vw" },
  { name: "reports", sizes: "(min-width: 900px) 30vw, 100vw" },
];

export function Product() {
  return (
    <section id="product" className="product section" aria-labelledby="product-title">
      <div className="section-head">
        <p className="kicker">{m.product.kicker}</p>
        <h2 id="product-title" className="section-title">
          {m.product.title}
        </h2>
        <p className="section-lede">{m.product.lede}</p>
      </div>
      <div className="spread">
        {SHEETS.map(({ name, sizes }) => (
          <figure key={name} className={`spread__sheet spread__sheet--${name}`}>
            <Shot name={name} alt={m.product.screens[name].alt} sizes={sizes} />
            <figcaption className="note">{m.product.screens[name].note}</figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}
