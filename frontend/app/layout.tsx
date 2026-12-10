import type { ReactNode } from 'react';
import { connection } from 'next/server';
import './style.css';

export const metadata = { title: 'Business Knowledge Assistant', description: 'Ask questions about your company documents.' };

export default async function Layout({ children }: { children: ReactNode }) {
  await connection();
  return <html lang="en"><body>{children}</body></html>;
}
