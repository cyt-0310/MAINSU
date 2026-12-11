import { useEffect, useState } from 'react';
import type { GoldenCircleAdvice, Session } from './VoiceInterview';
import { mean } from './reportScores';

// Below this average the lowest circle is marked as the priority; it matches the backend's cut-off for a follow-up item (0.75).
const CLEAR_SCORE = 75;

const circles = [
  { key: 'why_score', circle: 'why', gapLabel: '動機', ring: 'Why', name: '想法與動機' },
  { key: 'how_score', circle: 'how', gapLabel: '過程', ring: 'How', name: '方法與過程' },
  { key: 'what_score', circle: 'what', gapLabel: '成果', ring: 'What', name: '成果與影響' },
] as const;

/** Average of each topic's last cumulative Why/How/What score, and the follow-ups that targeted each one. */
export function goldenCircle(session: Session) {
  const topics = new Map<number, Session['answers']>();
  for (const answer of session.answers) {
    if (answer.topicIndex === undefined) continue;
    topics.set(answer.topicIndex, [...(topics.get(answer.topicIndex) ?? []), answer]);
  }
  const turns = [...topics.values()];
  return circles.map(circle => {
    const average = mean(turns.map(answers =>
      answers.filter(answer => answer.analysisDetails).at(-1)?.analysisDetails?.star?.[circle.key]));
    return {
      ...circle,
      score: average === null ? null : Math.round(average * 100),
      // The first gap item of one turn is what the next follow-up asks about.
      followups: turns.reduce((count, answers) => count + answers.filter((answer, index) =>
        answer.kind === 'followup' && answers[index - 1]?.gapItems?.[0]?.label === circle.gapLabel).length, 0),
    };
  });
}

export function GoldenCircle({ session, readOnly = false }: { session: Session; readOnly?: boolean }) {
  const [created, setCreated] = useState<GoldenCircleAdvice>();
  const [failed, setFailed] = useState(false);
  const rows = goldenCircle(session);
  const assessed = rows.map(row => row.score).filter((score): score is number => score !== null);
  const lowest = assessed.length ? Math.min(...assessed) : null;
  const advice = created ?? session.reportReview?.goldenCircle;
  const ready = !!session.reportReview?.complete;

  // The server writes the advice once per interview and returns the saved copy afterwards.
  async function load() {
    setFailed(false);
    try {
      const response = await fetch(`/api/voice-interviews/${session.id}/golden-circle`, { method: 'POST' });
      if (!response.ok) throw new Error();
      setCreated(await response.json());
    } catch {
      setFailed(true);
    }
  }
  const needed = ready && !readOnly && !advice && assessed.length > 0;
  useEffect(() => { if (needed) void load(); }, [session.id, needed]);

  return <section className="card golden-circle" aria-labelledby="golden-circle-title">
    <div className="card-title"><div>
      <h2 id="golden-circle-title">黃金圈分析</h2>
      <p>從 Why、How、What 三個層次，看你的回答說得多完整</p>
    </div></div>
    <div className="golden-circle-body">
      <svg className="golden-circle-rings" viewBox="0 0 200 200" aria-hidden="true">
        <circle className="what" cx="100" cy="100" r="97"/>
        <circle className="how" cx="100" cy="100" r="67"/>
        <circle className="why" cx="100" cy="100" r="36"/>
        <text x="100" y="24">成果</text>
        <text x="100" y="54">過程</text>
        <text x="100" y="105">動機</text>
      </svg>
      <ul className="golden-circle-scores">{rows.map(row => <li key={row.key} className={row.circle}>
        <h3>{row.name}<small>{row.ring}</small></h3>
        <div className="golden-circle-tags">
          {row.score !== null && row.score === lowest && row.score < CLEAR_SCORE && <span className="golden-circle-priority">優先加強</span>}
          {row.followups > 0 && <span>追問 {row.followups} 次</span>}
        </div>
        <strong>{row.score ?? '未評估'}{row.score !== null && <small>/ 100</small>}</strong>
        <div className="golden-circle-track" aria-hidden="true"><i style={{ width: `${row.score ?? 0}%` }}/></div>
      </li>)}</ul>
    </div>
    {advice && <div className="golden-circle-advice">{rows.map(row => {
      const item = advice[row.circle];
      return item && <article key={row.key} className={row.circle}>
        <h3>{row.name}<small>建議</small></h3>
        <ol>{item.suggestions.map((suggestion, index) => <li key={index}>
          <blockquote><small>你在第 {suggestion.number} 題說</small>「{suggestion.quote}」</blockquote>
          <p>{suggestion.advice}</p>
        </li>)}</ol>
        <div className="golden-circle-example"><b>可以這樣說</b><p>{item.example}</p></div>
      </article>;
    })}</div>}
    {!advice && assessed.length > 0 && (failed
      ? <p className="golden-circle-status" role="alert">建議暫時無法產生。<button type="button" onClick={() => void load()}>重試</button></p>
      : <p className="golden-circle-status" role="status">{readOnly ? '學生開啟這份報告後，會產生針對本場回答的建議。'
        : ready ? '正在依你這場的回答產生建議…' : '逐題評分完成後，會產生針對本場回答的建議。'}</p>)}
    <p className="golden-circle-note">分數為各主題最後一輪評估的平均，不含自我介紹。這三項已計入回答完整度的「經驗內容」，不會重複計分。</p>
  </section>;
}
