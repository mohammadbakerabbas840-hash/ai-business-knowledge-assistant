import { useFeatureCopy } from './interface-language';
import type { FeatureCopyKey } from './interface-feature-copy';

const categories: Record<string, FeatureCopyKey> = {
  retrieval: 'Missing or irrelevant evidence', generation: 'Incorrect answer', citation: 'Inaccurate citations',
  outdated: 'Outdated information', document_quality: 'Missing or unclear document', authorization: 'Access concern',
};
export type FeedbackDraft = {
  rating: 'helpful' | 'unhelpful';
  category?: string | null;
  note?: string | null;
  suggested_question?: string | null;
  expected_answer?: string | null;
};

export type FeedbackItem = FeedbackDraft & { id: number; status: 'pending' | 'accepted' | 'dismissed' };

export function AnswerFeedback({ busy, saved, onSave }: {
  busy: boolean; saved: boolean; onSave: (feedback: FeedbackDraft) => void;
}) {
  const { t } = useFeatureCopy();
  return <details className="documentAccess">
    <summary>{saved ? (t("Feedback saved")) : (t("Give feedback"))}</summary>
    <form onSubmit={event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      onSave({
        rating: fields.get('rating') === 'helpful' ? 'helpful' : 'unhelpful',
        category: String(fields.get('category') || '') || null,
        note: String(fields.get('note') || '') || null,
        suggested_question: String(fields.get('suggested_question') || '') || null,
        expected_answer: String(fields.get('expected_answer') || '') || null,
      });
    }}>
      <label>{t("Rating")}<select name="rating"><option value="helpful">{t("Helpful")}</option><option value="unhelpful">{t("Unhelpful")}</option></select></label>
      <label>{t("Category")}<select name="category">
        <option value="">{t("Choose if relevant")}</option>
        {Object.entries(categories).map(([key, label]) => <option value={key} key={key}>{t(label)}</option>)}
      </select></label>
      <label>{t("Note")}<textarea name="note" maxLength={2000} rows={2} /></label>
      <details><summary>{t("Suggest an evaluation example")}</summary>
        <label>{t("Question")}<textarea name="suggested_question" maxLength={1000} rows={2} /></label>
        <label>{t("Expected answer")}<textarea name="expected_answer" maxLength={2000} rows={2} /></label>
      </details>
      <p className="muted">{t("Reviewers see what you enter here. Your conversation stays private.")}</p>
      <button disabled={busy}>{t("Save feedback")}</button>
    </form>
  </details>;
}

export function FeedbackReview({ items, busy, onReview, onExport, onClose }: {
  items: FeedbackItem[]; busy: boolean; onReview: (id: number, status: 'accepted' | 'dismissed') => void;
  onExport: () => void; onClose: () => void;
}) {
  const { t } = useFeatureCopy();
  return <section className="comparisonPanel" aria-labelledby="feedback-title">
    <div className="comparisonToolbar">
      <h2 id="feedback-title">{t("Feedback review")}</h2>
      <button type="button" disabled={busy} onClick={onExport}>{t("Export evaluation candidates")}</button>
      <button type="button" disabled={busy} onClick={onClose}>{t("Close")}</button>
    </div>
    {!items.length && <p className="muted">{t("No pending feedback.")}</p>}
    {items.map(item => <article className="diffBlock" key={item.id}>
      <h3>{t(item.rating === 'helpful' ? 'Helpful' : 'Unhelpful')}
        {item.category && Object.hasOwn(categories, item.category) && ' · ' + t(categories[item.category])}</h3>
      {item.note && <p dir="auto">{item.note}</p>}
      {item.suggested_question && <p dir="auto"><strong>{t("Suggested question")}</strong> {item.suggested_question}</p>}
      {item.expected_answer && <p dir="auto"><strong>{t("Expected answer")}</strong> {item.expected_answer}</p>}
      <button type="button" disabled={busy} onClick={() => onReview(item.id, 'accepted')}>{t("Accept")}</button>
      <button type="button" disabled={busy} onClick={() => onReview(item.id, 'dismissed')}>{t("Dismiss")}</button>
    </article>)}
  </section>;
}
