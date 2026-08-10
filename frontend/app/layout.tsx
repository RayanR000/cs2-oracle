import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { UserProvider } from "@/lib/UserContext";
import { ThemeProvider } from "@/lib/ThemeContext";
import MotionShell from "@/components/MotionShell";
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "CS2 Oracle",
  description: "Real-time Counter-Strike 2 item market analytics and price tracking",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${jetbrainsMono.variable} h-full antialiased`}
      data-theme="dark"
      suppressHydrationWarning
    >
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('theme');if(t)document.documentElement.setAttribute('data-theme',t);}catch(e){}})();`,
          }}
        />
      </head>
      <body className="min-h-full flex flex-col">
        {/* THE MARKET DESK: the category standard, played straight.
            THESIS: A market analytics dashboard where a visitor searches, reads a price history with
            a forecast band, and checks the published accuracy record beside it — the arrangement this
            category ships, at the craft bar of TradingView, Skinport, and CSGOStash, with the brand's
            anti-references still binding: no data-vomit density, no neon gaming chrome, no trading
            exuberance, no SaaS cookie-cutter.
            OWN-WORLD: Neutral slate ground in light and dark; one blue accent owns interaction and the
            forecast band; desaturated green/red belong to price deltas alone; Inter for notes, JetBrains
            Mono for every numeral; flat bordered panels, hairline grid, 4/6/8px radii, no shadows, no
            motion loops.
            STORY: The visitor understands a forecast as a measured band beside a price history and
            believes the error record because it is published with its cohort and horizon named; every
            surface reads in the standard order — item, price, context, chrome.
            FIRST VIEWPORT: The buoy header; a statement and a sounding search; the headline accuracy
            strip (directional verdict, hit rate vs chance, coverage, cohort — 7d horizon, named); a
            featured-item grid with price readouts; the market coverage row.
            FORM: The category standard, chosen via the standing exit on decision board 308b07a7 (roll
            seed 5654f592); craft bar TradingView / Skinport / CSGOStash.
            FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review,
            the verdict, and DESIGN.md */}
        <MotionShell>
          <ThemeProvider>
            <UserProvider>
              {children}
            </UserProvider>
          </ThemeProvider>
        </MotionShell>
      </body>
    </html>
  );
}
