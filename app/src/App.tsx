import { Forecast } from '@/sections/forecast';
import { Header } from '@/sections/header';
import { Hero } from '@/sections/hero';
import { Loyalty } from '@/sections/loyalty';
import { Reviews } from '@/sections/reviews';
import { Sales } from '@/sections/sales';

function App() {
  return (
    <div className="min-h-full bg-background">
      <Header />
      <main className="mx-auto flex max-w-[1200px] flex-col gap-[96px] px-xxl pb-[96px]">
        <Hero />
        <Sales />
        <Loyalty />
        <Reviews />
        <Forecast />
      </main>
      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-[1200px] flex-wrap justify-between gap-m px-xxl py-xl font-monospace text-200 text-muted-foreground">
          <span>Contoso V2 (SQLBI, MIT) · Snowflake + Microsoft Fabric</span>
          <a href="https://thiagofarias.dev" className="hover:text-foreground">thiagofarias.dev</a>
        </div>
      </footer>
    </div>
  );
}

export default App;
