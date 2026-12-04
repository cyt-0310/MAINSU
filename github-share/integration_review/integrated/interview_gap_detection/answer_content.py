"""Conservative checks for empty input, standalone template placeholders,
one- or two-character replies and microphone checks.

This does not judge correctness, relevance or detail. Measured on real answers, the
relevance models score such replies as on-topic, so they are caught here instead.
"""
import re
import unicodedata

MAX_TOO_SHORT = 2
MAX_MIC_CHECK = 30
# Questions about being heard, not statements such as "我負責麥克風".
MIC_CHECK = r'聽得?[到見](?:我的?聲音|我)?嗎|有聲音嗎|喂喂|麥克風.{0,4}嗎|收得?到(?:音|聲音)?嗎'


def no_content_reason(answer):
    text = unicodedata.normalize('NFKC', answer).strip()
    # Ignore Markdown/punctuation only when checking exact placeholder labels.
    compact = ''.join(char.lower() for char in text if char.isalnum())
    if not compact:
        return '回答只有空白或符號，沒有實質內容'
    labels = (
        r'(?:以下是|以下為)?(?:我的|本題的)?(?:測試用?|模擬)?(?:回答範例|範例回答|參考回答|示範回答|作答範例)',
        r'(?:以下是|以下為)(?:我的|本題的)?(?:測試用?|模擬)?(?:回答|作答)',
        r'請(?:在此|於此|輸入框內)?輸入(?:你的|您的|文字)?回答',
        r'(?:待補|待填|待填寫|待輸入|尚未作答|尚未回答)',
        r'(?:sampleanswer|exampleanswer|youranswerhere)',
        r'(?:嗯|呃|額|唔)+',
    )
    if any(re.fullmatch(pattern, compact) for pattern in labels):
        return '回答只有範例標籤、佔位文字或語助詞，沒有實質作答'
    # One or two characters ("嗨", "1", "對啊") cannot answer an interview question.
    # Three-character honest answers such as "SUM" or "不知道" still go to relevance.
    if len(compact) <= MAX_TOO_SHORT:
        return f'回答只有 {len(compact)} 個字，沒有實質作答'
    # A short reply that only checks the microphone ("聽得到嗎？", "喂喂").
    if len(compact) <= MAX_MIC_CHECK and re.search(MIC_CHECK, compact):
        return '回答是在確認麥克風或收音，沒有實質作答'
    return None
