export type InterfaceLocale = 'en' | 'ar';

export function interfaceFormattingLocale(locale: InterfaceLocale): string {
  return locale === 'ar' ? 'ar-u-ca-gregory-nu-arab' : 'en';
}

const en = {
  brand: 'Business Knowledge', workspace: 'Workspace', knowledge: 'Knowledge', management: 'Management',
  intelligence: 'Business intelligence', overview: 'Home', chat: 'AI Assistant', history: 'Conversations', search: 'Search', reviews: 'Reviews',
  documents: 'Documents', comparison: 'Compare documents', reports: 'Business reports', spreadsheet: 'Spreadsheet analytics',
  analytics: 'Usage analytics', feedback: 'Feedback review', administration: 'Organization',
  nav: 'Workspace navigation', menu: 'Menu', sidebar: 'Workspace menu', personal: 'Personal', personalWorkspace: 'Personal workspace',
  skip: 'Skip to content', language: 'Interface language', opening: 'Opening your workspace…',
  company: 'COMPANY KNOWLEDGE', heroStart: 'From documents', heroEnd: 'to answers.',
  heroDescription: 'Search your company files, ask questions in English or Arabic, and see the sources behind each answer.',
  createHeading: 'Create an account', signInHeading: 'Sign in to your workspace', name: 'Name', email: 'Email', password: 'Password',
  confirmPassword: 'Confirm password', wait: 'Please wait…', create: 'Create account', signIn: 'Sign in',
  accountExists: 'Already have an account? Sign in', accountNew: 'New here? Create an account',
  indexing: 'Indexing', indexingEmpty: 'No pending or failed documents.', openLibrary: 'Open document library',
  pending: 'Pending', processing: 'Processing', failed: 'Failed', darkMode: 'Dark mode',
  systemAppearance: 'Use system appearance', systemNotice: 'Using system appearance.', signOut: 'Sign out',
  unavailable: 'The server is unavailable. Try again shortly.', requestFailed: 'Request failed.', unexpected: 'Something went wrong.',
  preview: 'Document preview', closePreview: 'Close preview', previewUnavailable: 'Preview unavailable.',
  previewLoading: 'Loading indexed passages…', version: 'Version', archived: 'Archived',
  citationMissing: 'This citation location is no longer in the index.', emptyPreview: 'No passages on this page.',
  citationLocation: 'Citation location', previewPages: 'Preview pagination', previousPassages: 'Previous passages', nextPassages: 'Next passages',
} as const;

const ar: Record<keyof typeof en, string> = {
  intelligence: 'ذكاء الأعمال',
  brand: 'معرفة الأعمال', workspace: 'مساحة العمل', knowledge: 'المعرفة', management: 'الإدارة',
  overview: 'الرئيسية', chat: 'المساعد الذكي', history: 'المحادثات', search: 'البحث', reviews: 'المراجعات',
  documents: 'المستندات', comparison: 'مقارنة المستندات', reports: 'تقارير الأعمال', spreadsheet: 'تحليل جداول البيانات',
  analytics: 'تحليلات الاستخدام', feedback: 'مراجعة الملاحظات', administration: 'المؤسسة',
  nav: 'التنقّل في مساحة العمل', menu: 'القائمة', sidebar: 'قائمة مساحة العمل', personal: 'شخصية', personalWorkspace: 'مساحة العمل الشخصية',
  skip: 'انتقل إلى المحتوى', language: 'لغة الواجهة', opening: 'جارٍ فتح مساحة العمل…',
  company: 'معرفة المؤسسة', heroStart: 'من المستندات', heroEnd: 'إلى الإجابات.',
  heroDescription: 'ابحث في ملفات مؤسستك، واطرح أسئلة بالعربية أو الإنجليزية، واطّلع على المصادر التي تدعم كل إجابة.',
  createHeading: 'إنشاء حساب', signInHeading: 'تسجيل الدخول إلى مساحة العمل', name: 'الاسم', email: 'البريد الإلكتروني', password: 'كلمة المرور',
  confirmPassword: 'تأكيد كلمة المرور', wait: 'يرجى الانتظار…', create: 'إنشاء الحساب', signIn: 'تسجيل الدخول',
  accountExists: 'لديك حساب بالفعل؟ سجّل الدخول', accountNew: 'مستخدم جديد؟ أنشئ حسابًا',
  indexing: 'الفهرسة', indexingEmpty: 'لا توجد مستندات قيد الانتظار أو تعذّرت فهرستها.', openLibrary: 'فتح مكتبة المستندات',
  pending: 'قيد الانتظار', processing: 'قيد المعالجة', failed: 'تعذّرت المعالجة', darkMode: 'الوضع الداكن',
  systemAppearance: 'استخدام مظهر النظام', systemNotice: 'يُستخدم الآن مظهر النظام.', signOut: 'تسجيل الخروج',
  unavailable: 'الخادم غير متاح حاليًا. حاول مجددًا بعد قليل.', requestFailed: 'تعذّر تنفيذ الطلب.', unexpected: 'حدث خطأ غير متوقع.',
  preview: 'معاينة المستند', closePreview: 'إغلاق المعاينة', previewUnavailable: 'المعاينة غير متاحة.',
  previewLoading: 'جارٍ تحميل المقاطع المفهرسة…', version: 'الإصدار', archived: 'مؤرشف',
  citationMissing: 'لم يعد موضع الاستشهاد موجودًا في الفهرس.', emptyPreview: 'لا توجد مقاطع في هذه الصفحة.',
  citationLocation: 'موضع الاستشهاد', previewPages: 'صفحات المعاينة', previousPassages: 'المقاطع السابقة', nextPassages: 'المقاطع التالية',
};

export const interfaceCopy = { en, ar };

export function interfaceLocale(value?: string | null): InterfaceLocale {
  return value === 'ar' ? 'ar' : 'en';
}
