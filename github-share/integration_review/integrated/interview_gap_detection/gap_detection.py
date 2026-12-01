"""
資訊缺口判斷（流程圖 九-② 完整度計算、十、終止條件、十一、資訊缺口排序）。

這個檔案只有純規則運算，不呼叫 AI API、不載入模型，可以單獨測試：
    python tests/test_gap_detection.py
"""
from typing import Dict, List, Optional

from .config import (
    PASS_THRESHOLD, GAP_FIELDS, MAX_TOTAL_QUESTIONS, MAX_TOTAL_SECONDS, TOPIC_TIME_LIMIT,
)

ITEM_NAMES = {
    'why_score': '動機', 'how_score': '過程', 'what_score': '成果', 'role_score': '角色', 'action_score': '行動',
    'skill_score': '能力', 'attitude_score': '態度', 'knowledge_score': '知識',
    'reflection_score': '反思', 'challenge_score': '挑戰',
}


# ==============================================================================
# 九-②、累計完整度
# ==============================================================================

def merge_factors(new_details: Dict, previous_details: Optional[Dict] = None) -> Dict:
    """跨輪次 max 保障：同一主題內各細項分數只增不降。"""
    merged = {key: dict(values) for key, values in new_details.items()}
    if previous_details:
        for key, values in merged.items():
            prev = previous_details.get(key, {})
            for key, score in values.items():
                prior = prev.get(key)
                if prior is not None:
                    values[key] = prior if score is None else max(prior, score)
    return merged


def compute_completeness(details: Dict) -> Dict[str, Optional[float]]:
    """把 STAR／ASK／Gibbs 細項換算成三大欄位百分比。"""
    scores = {}
    for field in GAP_FIELDS:
        applicable = [score for score in details[field['detail_key']].values() if score is not None]
        scores[field['key']] = round(sum(applicable) / len(applicable) * 100, 1) if applicable else None
    return scores


def is_all_passed(scores: Dict[str, Optional[float]]) -> bool:
    return all(v >= PASS_THRESHOLD for v in scores.values() if v is not None)


# ==============================================================================
# 十、檢查終止條件
# ==============================================================================

def check_interview_end(total_questions: int, interview_elapsed: float) -> Optional[str]:
    if total_questions >= MAX_TOTAL_QUESTIONS:
        return f"全場已達 {MAX_TOTAL_QUESTIONS} 題"
    if interview_elapsed >= MAX_TOTAL_SECONDS:
        return f"全場已達 {MAX_TOTAL_SECONDS // 60} 分鐘"
    return None


def check_topic_end(all_passed: bool, followup_count: int, max_followups: int, topic_elapsed: float) -> Optional[str]:
    if all_passed:
        return f"適用面向的完整度均 >= {PASS_THRESHOLD}%"
    if followup_count >= max_followups:
        return f"追問已達上限 ({max_followups} 次)"
    if topic_elapsed >= TOPIC_TIME_LIMIT:
        return f"本主題時間已達 {TOPIC_TIME_LIMIT // 60} 分鐘"
    return None


# ==============================================================================
# 十一、資訊缺口排序
# ==============================================================================

def rank_information_gaps(scores: Dict[str, Optional[float]]) -> List[str]:
    """只比較未達門檻的欄位，分數低者優先；同分依 GAP_FIELDS 順序（個人特質 → 深度邏輯 → 經驗內容）。"""
    gaps = [(scores[f["key"]], i, f["key"]) for i, f in enumerate(GAP_FIELDS)
            if scores[f["key"]] is not None and scores[f["key"]] < PASS_THRESHOLD]
    gaps.sort()
    return [key for _, _, key in gaps]


def gap_field(key: str) -> Dict:
    return next(f for f in GAP_FIELDS if f["key"] == key)


def select_gap_items(details, gaps):
    candidates = []
    for rank, dimension in enumerate(gaps):
        for key, label in ITEM_NAMES.items():
            score = details[gap_field(dimension)['detail_key']].get(key)
            if score is not None and score < .75:
                candidates.append((score, rank, {'dimension': dimension, 'key': key, 'label': label, 'score': score}))
    primary = min((item for item in candidates if item[1] == 0), key=lambda item: item[0])
    secondary = sorted((item for item in candidates if item is not primary), key=lambda item: item[:2])[:2]
    return [primary[2], *(item[2] for item in secondary)]


# ==============================================================================
# 整合：九-② → 十 → 十一
# ==============================================================================

def detect_gap(
    new_details: Dict,
    previous_details: Optional[Dict],
    followup_count: int,
    max_followups: int,
    total_questions: int,
    interview_elapsed: float,
    topic_elapsed: float,
) -> Dict:
    """
    輸入本輪 LLM 細項分數與目前面試狀態，輸出下一步決策：
      decision = "end_interview"（結束面試）／"switch_topic"（切換主題）／"follow_up"（追問 target_gap）
    """
    details = merge_factors(new_details, previous_details)
    scores = compute_completeness(details)
    all_passed = is_all_passed(scores)
    gaps = rank_information_gaps(scores)

    result = {
        "details": details,
        "scores": scores,
        "is_all_passed": all_passed,
        "gaps": gaps,
        "target_gap": None,
        "gap_items": [],
        "decision": None,
        "reason": None,
    }

    end_reason = check_interview_end(total_questions, interview_elapsed)
    if end_reason:
        result.update(decision="end_interview", reason=end_reason)
        return result

    topic_end = check_topic_end(all_passed, followup_count, max_followups, topic_elapsed)
    if topic_end:
        result.update(decision="switch_topic", reason=topic_end)
        return result

    target = gaps[0]
    result.update(
        decision="follow_up",
        target_gap=target,
        gap_items=select_gap_items(details, gaps),
        reason=f"{gap_field(target)['name']} {scores[target]}% 最低，優先追問",
    )
    return result
