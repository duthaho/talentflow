import { BuiltBy } from "@/components/BuiltBy";
import { DemoSection } from "@/components/DemoSection";
import { Facts } from "@/components/Facts";
import { Footer } from "@/components/Footer";
import { Hero } from "@/components/Hero";
import { Masthead } from "@/components/Masthead";
import { Patterns } from "@/components/Patterns";
import { Product } from "@/components/Product";
import { RevealOnView } from "@/components/RevealOnView";
import { RunIt } from "@/components/RunIt";
import { messages as m } from "@/messages";

export default function Home() {
  return (
    <>
      <a className="skip" href="#demo">
        {m.nav.skip}
      </a>
      <Masthead />
      <main id="top">
        <Hero />
        <Facts />
        <DemoSection />
        <Patterns />
        <Product />
        <RunIt />
        <BuiltBy />
      </main>
      <Footer />
      <RevealOnView />
    </>
  );
}
