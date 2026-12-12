// 範例 prompt 庫:StepPanel 的「套用範例 prompt」選單。
//
// 寫法慣例(與後端 sop.render_prompt 對齊):
//   * {步驟id} 會被換成該步驟的輸出;只有「前面步驟的 id」會被替換。
//   * 其他大括號原樣送給模型,所以 JSON 範例直接寫單一大括號即可,不必跳脫。
//
// 範例裡的 {{INPUT}} 不是給後端看的:套用時由 applyExample() 換成「上一步」的
// 佔位符(例如 {step-1});沒有前面步驟時換成一行提示,請使用者自己貼資料。
//
// kinds:這個範例適用的步驟種類。'tool+model' 的範例是配合特定工具的輸出格式。

export const PROMPT_EXAMPLES = [
  {
    id: 'summarize',
    title: '重點摘要',
    kinds: ['model'],
    hint: '把長文件整理成條列重點。適合放在「抓取知識庫文件」之後,用 small 等級即可。',
    prompt: `你是投資研究助理。請閱讀以下資料,為每一家公司分別整理重點摘要。

要求:
- 每家公司 5 到 8 點,每點一句話。
- 保留具體數字與單位(營收、毛利率、EPS、成長率),不要改寫成「大幅成長」這類形容詞。
- 只根據資料內容,資料沒寫的不要推測。
- 以公司名稱作為小標題。

# 資料
{{INPUT}}`,
  },
  {
    id: 'classify',
    title: '分類標註',
    kinds: ['model'],
    hint: '把條列重點逐條貼上分類標籤,方便後續步驟分面向處理。',
    prompt: `請將以下每一條重點分類為「財務面」或「基本面」。

定義:
- 財務面:營收、獲利、毛利率、EPS、現金流、資本支出等可量化的財務數字。
- 基本面:產品、客戶、產能、技術、市場需求、競爭與策略。

輸出格式:每條一行,格式為「[分類][公司] 原文」。不要增刪或改寫原文,不要加總結。

# 重點清單
{{INPUT}}`,
  },
  {
    id: 'cross-compare',
    title: '前後期交叉比對(QoQ / YoY)',
    kinds: ['model'],
    hint: '需要計算與推論,建議用 advanced 等級,soft/hard limit 抓 20,000 左右。',
    prompt: `請根據以下資料,對每一家公司分別進行 QoQ(對前一季)與 YoY(對去年同季)比較。

比較項目:營收、毛利率、營業利益率、EPS、資本支出。

對每個項目請寫出:
1. 本季數值、前一季數值、去年同季數值。
2. 變化幅度(百分比或百分點),並列出算式。
3. 一句話說明資料中提到的可能原因;資料沒有說明原因時寫「資料未說明」。

若某個數值在資料中找不到,寫「未提供」,不要估算。

# 資料
{{INPUT}}`,
  },
  {
    id: 'extract-guidance',
    title: '擷取財測與展望',
    kinds: ['model'],
    hint: '資訊擷取型任務:重點是「沒寫的就說沒寫」,避免模型自行補數字。',
    prompt: `請從以下資料中,擷取每一家公司對「下一季」與「全年」的財測與展望。

逐項列出:
- 下一季營收區間
- 下一季毛利率區間
- 全年 EPS 預估
- 管理階層對需求或產能的展望(一句話)

每一項後面用括號標注出處(哪一份文件、哪一段)。資料中沒有提供的項目,明確寫「未提供」。

# 資料
{{INPUT}}`,
  },
  {
    id: 'comparison-json',
    title: '比較表 JSON(給「輸出 Excel+PPT」工具)',
    kinds: ['model'],
    hint:
      '「輸出 Excel+PPT」工具會讀這一步的輸出。把此步驟放在該工具的正前方(工具會取上一步的輸出)。建議 advanced 等級。',
    prompt: `請整合以下分析,比較標的 A 與標的 B,並只輸出 JSON(不要 markdown code fence,不要任何說明文字)。

JSON 格式:
{"columns": ["比較項目", "標的A", "標的B", "優劣判定"],
 "rows": [{"item": "比較項目名稱", "a": "標的A的數值或敘述", "b": "標的B的數值或敘述", "verdict": "何者較優,加一句理由"}],
 "analysis": "整體優劣總評,300 字以內"}

rows 至少涵蓋:營收規模與成長、毛利率、營業利益率、EPS 與成長、資本支出強度、下一季展望、全年 EPS 預估。
數值一律引用下方分析中的數字,找不到的寫「未提供」。

# 分析內容
{{INPUT}}`,
  },
  {
    id: 'valuation-json',
    title: '估值 JSON(給「估價模型」工具)',
    kinds: ['tool+model'],
    hint: '配合「估價模型」工具:工具會讀 eps_a / eps_b 乘上你設定的 P/E 情境,輸出 valuation.pptx。',
    prompt: `請從以下財測資料中,擷取兩家公司的「全年 EPS 預估」,並各寫一段 100 字以內的估值解讀。

只輸出 JSON(不要 markdown code fence,不要任何說明文字),格式:
{"eps_a": 數字, "eps_b": 數字, "narrative_a": "標的A的估值解讀", "narrative_b": "標的B的估值解讀"}

eps_a、eps_b 必須是數字(不要加引號、不要帶單位)。

# 財測資料
{{INPUT}}`,
  },
  {
    id: 'risks',
    title: '風險與待查核事項',
    kinds: ['model'],
    hint: '讓模型挑出需要人工確認的地方,適合放在流程後段作為人工審核的輸入。',
    prompt: `請以審慎的投資研究主管角度,檢視以下分析內容,列出:

1. 主要風險(最多 5 項):每項一句話,並說明對哪一家公司影響較大。
2. 待人工查核事項(最多 5 項):分析中缺少依據、數字前後不一致、或需要對照原始文件確認的地方。

不要重述分析內容本身,也不要提出買賣建議。

# 分析內容
{{INPUT}}`,
  },
  {
    id: 'exec-summary',
    title: '給主管的一頁結論',
    kinds: ['model'],
    hint: '流程最後一步常用:把前面的分析濃縮成決策者讀得完的長度。',
    prompt: `請把以下分析濃縮成給部門主管看的一頁結論,使用繁體中文。

結構:
- 第一段(兩句話):最重要的結論。
- 「關鍵數字」:3 到 5 個條列,每條一個數字加一句意義。
- 「需要決定的事」:1 到 3 個條列。

全文 300 字以內。這是分析摘要,不是投資建議,最後加上一句「以上為 AI 整理之分析摘要,決策前請由研究員覆核」。

# 分析內容
{{INPUT}}`,
  },
  {
    id: 'fact-check',
    title: '品質檢查:比對輸出與原始資料',
    kinds: ['model'],
    hint: '需要同時引用兩個步驟:套用後,把「待檢查內容」那一段的佔位符換成要檢查的步驟。',
    prompt: `請逐一檢查「待檢查內容」中的每一個數字與事實陳述,是否能在「原始資料」中找到依據。

輸出一張清單,每行格式:「陳述 → 有依據 / 無依據 / 與原始資料不符(原始資料寫的是 …)」。
最後一行寫出「無依據」與「不符」的總數。若全部都有依據,最後一行寫「全部通過」。

# 原始資料
{{INPUT}}

# 待檢查內容
(請點下方的佔位符,插入要檢查的步驟)`,
  },
]

const NO_INPUT_HINT = '(請在此貼上資料,或點下方的佔位符插入前面步驟的輸出)'

// 把範例裡的 {{INPUT}} 換成上一步的佔位符;沒有前面步驟時給提示文字。
export function applyExample(example, priorStepIds) {
  const last = priorStepIds[priorStepIds.length - 1]
  return example.prompt.replaceAll('{{INPUT}}', last ? `{${last}}` : NO_INPUT_HINT)
}

// prompt 裡引用了哪些「不是前面步驟 id」的佔位符——執行時不會被替換,多半是打錯
// 或引用了排在後面的步驟。含 `{{` 的舊式跳脫寫法不檢查(後端走相容路徑)。
export function unknownPlaceholders(prompt, priorStepIds) {
  if (!prompt || prompt.includes('{{')) return []
  const known = new Set(priorStepIds)
  const found = new Set()
  for (const m of prompt.matchAll(/\{([A-Za-z0-9_][A-Za-z0-9_-]*)\}/g)) {
    if (!known.has(m[1])) found.add(m[1])
  }
  return [...found]
}
