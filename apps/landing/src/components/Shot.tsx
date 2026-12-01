import screens from "@/content/screens.json";

export type ScreenName = keyof typeof screens.screens;

// A theme pair of real screenshots; CSS shows only the one matching the theme, so only it loads.
export function Shot({ name, alt, sizes }: { name: ScreenName; alt: string; sizes: string }) {
  const { width, height } = screens.screens[name];
  return (
    <>
      {(["light", "dark"] as const).map((theme) => (
        <img
          key={theme}
          className={`shot--${theme}`}
          src={`/screens/${name}-${theme}-1x.webp`}
          srcSet={`/screens/${name}-${theme}-1x.webp ${width}w, /screens/${name}-${theme}-2x.webp ${width * 2}w`}
          sizes={sizes}
          width={width}
          height={height}
          alt={alt}
          loading="lazy"
          decoding="async"
        />
      ))}
    </>
  );
}
