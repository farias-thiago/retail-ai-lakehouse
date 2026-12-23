import { Github, Moon, Sun } from 'lucide-react';

import { useThemeContext } from '@/hooks/theme.context';

const LINKS = [
  ['Sales', '#sales'],
  ['Loyalty', '#loyalty'],
  ['Reviews', '#reviews'],
  ['Forecast', '#forecast'],
] as const;

export function Header() {
  const { isDark, toggleTheme } = useThemeContext();
  return (
    <nav className="sticky top-0 z-10 border-b border-border bg-background/85 backdrop-blur">
      <div className="mx-auto flex max-w-[1200px] items-center justify-between gap-l px-xxl py-m">
        <a href="#top" className="font-monospace text-200 font-medium">retail-ai-lakehouse</a>
        <div className="hidden items-center gap-xl sm:flex">
          {LINKS.map(([label, href]) => (
            <a key={href} href={href} className="text-300 text-muted-foreground transition-colors hover:text-foreground">
              {label}
            </a>
          ))}
        </div>
        <div className="flex items-center gap-s">
          <a href="https://github.com/farias-thiago/retail-ai-lakehouse" target="_blank" rel="noreferrer"
            aria-label="Source on GitHub"
            className="rounded-full p-s text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
            <Github className="icon-size-300" />
          </a>
          <button onClick={toggleTheme} aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
            className="rounded-full border border-border p-s text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
            {isDark ? <Sun className="icon-size-200" /> : <Moon className="icon-size-200" />}
          </button>
        </div>
      </div>
    </nav>
  );
}
