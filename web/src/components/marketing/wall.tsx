import type { CSSProperties } from "react";

/**
 * The scroll scene under the hero: a wall of roles, and as the page scrolls
 * the dealbreakers and the matching strike most of them out until three are
 * left. The motion is CSS only (a view timeline on the tall section, see
 * globals.css); where that is not supported, or motion is turned down, the
 * scene is a normal block showing the end state. All example data.
 */
type Why = "remote" | "crypto" | "fit" | "keep";

const WALL: [string, Why][] = [
  ["Backend Engineer, Coinly", "crypto"],
  ["Platform Engineer, Brightside", "remote"],
  ["iOS Engineer, Tallow", "fit"],
  ["Senior Backend Engineer, Northwind", "keep"],
  ["Staff Engineer, Fernhill", "remote"],
  ["Data Analyst, Marlowe", "fit"],
  ["Protocol Engineer, Chainforge", "crypto"],
  ["Frontend Engineer, Opal", "fit"],
  ["Site Reliability Engineer, Quay Street", "remote"],
  ["Payments Platform Engineer, Arden", "keep"],
  ["Machine Learning Engineer, Verity", "fit"],
  ["Engineering Manager, Harborline", "keep"],
  ["Payments Engineer, Lumen Pay", "remote"],
  ["Smart Contract Engineer, Mintlane", "crypto"],
  ["QA Lead, Pinecrest", "fit"],
  ["Backend Engineer, Juniper Health", "remote"],
  ["Android Engineer, Wren", "fit"],
  ["DevOps Engineer, Saltbox", "remote"],
  ["Product Designer, Alder", "fit"],
  ["Wallet Engineer, Keyring", "crypto"],
  ["Data Engineer, Foxglove", "fit"],
  ["Backend Engineer, Hollis & Co", "remote"],
  ["Security Engineer, Brackenridge", "fit"],
  ["Solutions Engineer, Tidewater", "fit"],
  ["Platform Engineer, Sorrel", "remote"],
  ["Exchange Engineer, Blockhouse", "crypto"],
  ["Support Engineer, Larkspur", "fit"],
  ["Backend Engineer, Meridian Freight", "remote"],
  ["Technical Writer, Understory", "fit"],
  ["Staff Engineer, Castellan", "fit"],
  ["Database Engineer, Ironwood", "remote"],
  ["Game Engineer, Paper Kite", "fit"],
  ["Node Operator, Stakewell", "crypto"],
  ["Embedded Engineer, Halyard", "fit"],
];

const FINAL = [
  ["Senior Backend Engineer", "Northwind · Remote (India) · Strong fit"],
  ["Payments Platform Engineer", "Arden · Remote (India) · Fit"],
  ["Engineering Manager", "Harborline · Remote (India) · Stretch"],
];

/** When each wave strikes, as a share of the pinned scroll. */
const WAVES: Record<Exclude<Why, "keep">, { from: number; to: number; label: string }> = {
  remote: { from: 5, to: 24, label: "Remote only" },
  crypto: { from: 26, to: 40, label: "No crypto companies" },
  fit: { from: 42, to: 62, label: "Not a fit for you" },
};

const range = (s: number, e: number) => ({ "--s": `${s.toFixed(1)}%`, "--e": `${e.toFixed(1)}%` }) as CSSProperties;

export function Wall() {
  const seen: Record<string, number> = {};
  const count = (w: Why) => WALL.filter(([, why]) => why === w).length;
  return (
    <section className="wall" aria-labelledby="wall-h">
      <div className="wall-stage mx-auto flex w-full max-w-6xl flex-col justify-center gap-6 px-4 pt-24 pb-10 sm:gap-8 sm:px-6">
        <div className="grid">
        <div className="wall-body flex flex-col gap-6 [grid-area:1/1] sm:gap-8">
        <ul className="flex flex-wrap gap-2" aria-label="The rules at work">
          {(Object.keys(WAVES) as (keyof typeof WAVES)[]).map((w) => (
            <li key={w} className="wall-chip rounded-full border border-foreground px-4 py-2 text-sm font-medium" style={range(WAVES[w].from - 4, WAVES[w].from + 2)}>
              {WAVES[w].label}
            </li>
          ))}
        </ul>

        <ul className="font-display flex flex-wrap gap-x-1 gap-y-1 text-[clamp(0.9rem,min(2.5dvh,4.2vw),1.5rem)] leading-snug" aria-hidden>
          {WALL.map(([title, why], i) => {
            if (why === "keep") {
              return (
                <li key={title} className={`wall-item wall-keep ${i >= 14 ? "max-sm:hidden" : ""}`} style={range(62, 68)}>
                  {title}
                </li>
              );
            }
            const wave = WAVES[why];
            const j = (seen[why] = (seen[why] ?? -1) + 1);
            const start = wave.from + ((wave.to - wave.from - 6) * j) / Math.max(1, count(why) - 1);
            return (
              <li key={title} className={`wall-item wall-out ${i >= 14 ? "max-sm:hidden" : ""}`} style={range(start, start + 6)}>
                {title}
              </li>
            );
          })}
        </ul>
        </div>
        {/* The finale: the wall falls away and the three that are left take the screen. */}
        <ol className="wall-final [grid-area:1/1]" aria-hidden>
          {FINAL.map(([title, where], i) => (
            <li key={title} style={range(76 + i * 4, 84 + i * 4)}>
              <span className="font-display block text-[clamp(1.75rem,5.4vw,4.75rem)] leading-[1.02] tracking-[-0.03em]">{title}</span>
              <span className="text-muted-foreground mt-1 block text-base sm:text-lg">{where}</span>
            </li>
          ))}
        </ol>
        </div>

        <div className="grid">
          <p className="wall-cap wall-cap-1 font-display text-3xl tracking-[-0.02em] text-balance sm:text-5xl" style={range(21, 25)}>
            Job boards are read every few hours.
          </p>
          <p className="wall-cap wall-cap-2 font-display text-3xl tracking-[-0.02em] text-balance sm:text-5xl" style={range(24, 64)}>
            Your dealbreakers set roles aside.
          </p>
          <h2 id="wall-h" className="wall-cap wall-cap-3 font-display text-3xl tracking-[-0.02em] text-balance sm:text-5xl" style={range(62, 67)}>
            What is left is <em>worth your morning.</em>
          </h2>
        </div>
        <p className="text-muted-foreground -mt-4 text-sm">Example data.</p>
      </div>
    </section>
  );
}
