import type { Metadata } from 'next';
import './styles.css';
export const metadata: Metadata = { title: 'FareWander · Find your next somewhere', description: 'Explore flexible trips with a way home. Fixture-only demonstration; no live or bookable fares.', robots: { index: false, follow: false } };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
