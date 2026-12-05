import type { Session, Answer } from './VoiceInterview';

export function mean(values: (number|null|undefined)[]): number|null {
  const valid=values.filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));
  return valid.length?valid.reduce((a,b)=>a+b,0)/valid.length:null;
}
const clamp=(n:number)=>Math.max(0,Math.min(100,n));
export function oralParts(a:Answer) {
  const m=a.metrics;
  if(a.mode!=="voice"||!m?.sufficient||m.rate===null||a.duration<=0)return null;
  // Broad provisional ranges, not a single ideal speech rate. Short natural pauses are not penalized.
  const rate=clamp(100-Math.max(0,100-m.rate,m.rate-260)*0.7);
  const count=Array.from(a.text.replace(/[^\p{L}\p{N}]/gu,'')).length;
  const fillers=Object.values(m.fillers).reduce((n,x)=>n+x,0);
  const filler=clamp(100-Math.max(0,fillers/Math.max(1,count)*100-3)*5);
  const longPauses=m.pauses.reduce((n,p)=>n+Math.max(0,p.duration-2),0);
  const pause=clamp(100-Math.max(0,longPauses/a.duration*100-10)*2);
  const time=a.timedOut?60:100;
  return {rate,filler,pause,time,total:rate*.3+filler*.3+pause*.2+time*.2};
}
export const grade=(n:number|null)=>n===null?'未評定':n>=90?'A':n>=80?'B':n>=70?'C':n>=60?'D':'E';
/** Indicator weights inside a self-introduction or portfolio topic. */
export function scoreWeights(textMode:boolean) {
  return textMode
    ? {completeness:45/90,relevance:25/90,consistency:20/90,oral:0}
    : {completeness:.45,relevance:.25,consistency:.20,oral:.10};
}
/** Indicator weights inside a common question bank topic; there is no portfolio to be consistent with. */
export function commonScoreWeights(textMode:boolean) {
  return textMode
    ? {completeness:.5,relevance:.5,consistency:0,oral:0}
    : {completeness:.4,relevance:.4,consistency:0,oral:.2};
}
export type TopicKind='自我介紹'|'學習歷程'|'常見問題';
/** Share of the total score for each topic of that kind. */
export const topicWeights:Record<TopicKind,number>={'自我介紹':.10,'學習歷程':.25,'常見問題':.20};
export function topicKind(type:string|undefined,index:number):TopicKind {
  // Interviews from before topic types were recorded: the first topic is the self-introduction.
  return type==='常見問題'?'常見問題':type==='自我介紹'||(!type&&index===0)?'自我介紹':'學習歷程';
}
const weighted=(parts:[number|null,number][])=>{
  const valid=parts.filter((p):p is [number,number]=>p[0]!==null&&p[1]>0);
  const sum=valid.reduce((n,[,w])=>n+w,0);
  return sum?valid.reduce((n,[v,w])=>n+v*w,0)/sum:null;
};

export type TopicScore={title:string;kind:TopicKind;weight:number;completeness:number|null;relevance:number|null;oral:number|null;consistency:number|null;total:number|null};

export function practiceTopics(session: Session) {
  const reviews = new Map(session.reportReview?.questions.map(review => [review.number, review]));
  const answers = session.answers.map((answer, index) => ({
    a: answer, number: index + 1, review: reviews.get(index + 1),
  }));
  return (session.summary?.topics ?? []).map((topic, index) => {
    const turns = answers.filter(({ a }) => a.topicIndex === index);
    const intro = topicKind(topic.type, index) === '自我介紹';
    return {
      title: topic.title, intro, turns,
      completeness: intro ? null : mean(['trait', 'depth', 'exp'].map(key => topic.scores?.[key])),
      relevance: mean(turns.map(turn => turn.review?.relevance)),
    };
  }).filter(topic => topic.turns.length > 0);
}

/**
 * Total = self-introduction 10% + each portfolio topic 25% + each common question 20%.
 * Inside a topic: introduction and portfolio topics use completeness 45 / relevance 25 / consistency 20 / oral 10
 * (text: the first three in proportion); common questions use relevance 40 / completeness 40 / oral 20
 * (text: relevance 50 / completeness 50). Missing scores are left out and the rest re-weighted.
 */
export function scores(session:Session):{total:number|null;completeness:number|null;relevance:number|null;consistency:number|null;oral:number|null;topics:TopicScore[]} {
  if (session.id.startsWith('free-') || session.practice) {
    const topics = session.practice && session.practicePlan === 'paid' ? practiceTopics(session) : [];
    return {
      total: null,
      completeness: mean(topics.map(topic => topic.completeness)),
      relevance: mean(topics.map(topic => topic.relevance)),
      consistency: null, oral: null, topics: [],
    };
  }
  const textMode=isTextSession(session);
  const topics=session.summary?.topics??[];
  const rows=session.reportReview?.questions??[];
  const review=session.reportReview;
  const consistency=review && review.version>=3
    ? review.consistencySummary?.score ?? null
    : rows.some(row=>row.consistency===100) ? 100 : null;
  const groups:TopicScore[]=topics.map((t,i)=>{
    const kind=topicKind(t.type,i);
    const w=kind==='常見問題'?commonScoreWeights(textMode):scoreWeights(textMode);
    const answers=session.answers.map((a,j)=>({a,j})).filter(({a})=>a.topicIndex===i);
    const c=mean(['trait','depth','exp'].map(k=>t.scores?.[k]));
    const r=mean(answers.map(({j})=>rows.find(x=>x.number===j+1)?.relevance));
    const oral=textMode?null:mean(answers.map(({a})=>oralParts(a)?.total));
    const topicConsistency=kind==='常見問題'?null:review && review.version>=4
      ? review.consistencySummary?.topics?.[i]?.score ?? null
      : consistency;
    // A topic without an answer has no score; it does not count as zero.
    const total=answers.length?weighted([[c,w.completeness],[r,w.relevance],[topicConsistency,w.consistency],[oral,w.oral]]):null;
    return {title:t.title,kind,weight:topicWeights[kind],completeness:c,relevance:r,oral,consistency:topicConsistency,total};
  });
  const completeness=mean(groups.map(g=>g.completeness));
  const relevance=mean(groups.map(g=>g.relevance));
  const oral=mean(groups.map(g=>g.oral));
  // Do not silently treat a failed or unfinished AI assessment as not applicable.
  const content=weighted(groups.map(g=>[g.total,g.weight]));
  const total=review?.complete&&relevance!==null?content:null;
  return {total,completeness,relevance,consistency,oral,topics:groups};
}
export function isTextSession(session:Session) {
  return session.mode==="text" || (session.answers.length>0&&session.answers.every(a=>a.mode==="text"));
}

export function isPracticeSession(session: Session) {
  return session.practice === true || session.id.startsWith("free-");
}

export type PracticeHistoryPlan = "free" | "paid" | "legacy";

export const practicePlanLabels: Record<PracticeHistoryPlan, string> = {
  free: "免費版", paid: "付費版", legacy: "舊版",
};

export function practiceHistoryPlan(session: Session): PracticeHistoryPlan {
  return session.practicePlan ?? (session.id.startsWith("free-") ? "free" : "legacy");
}
