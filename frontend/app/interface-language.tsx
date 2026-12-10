'use client';

import { createContext, useContext } from 'react';
import { featureCopy, type FeatureCopyKey } from './interface-feature-copy';
import { interfaceFormattingLocale, type InterfaceLocale } from './interface-copy';

export const InterfaceLanguage = createContext<InterfaceLocale>('en');

export function translateFeature(locale: InterfaceLocale, key: FeatureCopyKey): string {
  return locale === 'ar' ? featureCopy[key] : key;
}

export function translateInterfaceValue(locale: InterfaceLocale, value: string): string {
  return Object.hasOwn(featureCopy, value) ? translateFeature(locale, value as FeatureCopyKey) : value;
}

export function formatInterfaceDecimal(locale: InterfaceLocale, value: string): string {
  return locale === 'ar' ? value.replace(/[0-9.]/g, part => part === '.' ? '٫' : '٠١٢٣٤٥٦٧٨٩'[Number(part)]) : value;
}

export function formatInterfaceDate(formatter: Intl.DateTimeFormat, value: string): string {
  const normalized = value.replace(' ', 'T');
  const parsed = new Date(/^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d$/.test(normalized) ? normalized + 'Z' : normalized);
  return Number.isNaN(parsed.getTime()) ? value : formatter.format(parsed);
}

export function useFeatureCopy() {
  const locale = useContext(InterfaceLanguage);
  const formattingLocale = interfaceFormattingLocale(locale);
  return {
    t: (key: FeatureCopyKey) => translateFeature(locale, key),
    locale,
    number: new Intl.NumberFormat(formattingLocale),
    date: new Intl.DateTimeFormat(formattingLocale, { dateStyle: 'medium', timeStyle: 'short' }),
  };
}
