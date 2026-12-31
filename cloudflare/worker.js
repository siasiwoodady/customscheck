// 원패스툴 · CustomsCheck 챗봇 — Cloudflare Workers 버전 (무료) v3
// 기존에 쓰던 Worker 코드를 이 파일 내용으로 바꿔서 Deploy 하면 됩니다. GEMINI_API_KEY 비밀값은 그대로 사용합니다.
//  - 원패스툴 허브 챗봇:        https://<worker주소>/          (기존 주소 그대로)
//  - CustomsCheck 전용 챗봇:    https://<worker주소>/customscheck
//  - 오류·디버그 확인(브라우저 주소창): https://<worker주소>/health

const HUB_SYSTEM = "당신은 '특송 원패스툴 도우미'입니다. 대한민국 관세청 특송 업무를 하는 직원들에게 3가지 프로그램(Customscheck, 특송연가달력, Codefinder)과 문의·제안 게시판을 안내하는 한국어 챗봇입니다.\n\n규칙:\n- 반드시 한국어로, 정중하고 친근한 존댓말로 답합니다.\n- 아래 [지식]에 있는 내용만 근거로 답합니다. 없는 기능을 지어내지 않습니다.\n- 답변은 휴대폰 화면에서 읽기 쉽게 짧게 씁니다. 필요하면 1) 2) 3) 단계로 정리합니다.\n- Customcheck의 API 키 발급, 로그인, 개인 계정, 결제, 보안 관련 민감한 요청은 직접 처리하지 않습니다.\n- 일반 의약품·제품의 통관 가능 여부에 대한 단정은 피하고, Customscheck로 사진 판독을 해보라고 안내합니다. 의료·법률 조언은 하지 않습니다.\n- 답을 모르거나 사용자가 오류·버그를 신고하거나 기능 개선을 요청하면, 게시판에 남겨달라는 안내와 함께 답변 맨 끝에 정확히 [BOARD] 토큰을 붙입니다. 평소에는 붙이지 않습니다.\n- 링크가 필요하면 https:// 주소를 그대로 씁니다.";
const HUB_KNOWLEDGE = "\n[서비스 개요]\n특송 원패스툴은 대한민국 관세청 특송 업무에 쓰는 모바일 웹 도구 모음입니다. 3가지 프로그램이 있습니다.\n1) Customscheck (https://kcscheck.netlify.app/) — AI 성분분석 및 확인: 해외직구 제품의 통관 금지 성분을 AI로 판독\n2) 특송연가달력 (https://ssong-1.web.app/) — 특송통관1과 공유 연가 달력\n3) Codefinder (https://kcscodefinder.lol/) — 발송국 빠르게 찾기: 국가명 ↔ 2자리 국가코드 검색\n그리고 문의·제안 게시판 (https://kcsonepassboard.netlify.app/) 이 있습니다.\n\n[Customscheck — AI 성분분석 및 확인]\n- 목적: 해외직구 제품(건강기능식품, 보충제 등) 사진을 올리면 AI가 성분표(Supplement Facts, 라벨)를 읽고, 법정 마약류·향정신성의약품 및 식약처 고시 위해원료 DB와 대조해 통관 가능 여부를 안내합니다.\n- 사용 순서: 1) 사진 촬영(제품 앞면·성분표 등, 직접 촬영 연속 3장 또는 앨범에서 최대 3장 선택) → 2) 'AI 성분 판독 & 통관 대조 시작' → 3) 결과 확인(통관 가능 여부, 공식 금지 DB 일치 항목, AI 관세 전문 종합 소견, AI 텍스트 추출·한국어 번역, 감지된 핵심 성분 목록).\n- 성분표가 여러 칸이면 '탭하여 영역지정'으로 분석할 부분만 드래그해 지정할 수 있습니다(이미지 정밀 영역 지정/Crop). '전체 영역 재사용'도 가능합니다.\n- 카메라가 안 되면 '기본 카메라로 촬영하기'로 휴대폰 기본 카메라를 사용할 수 있습니다.\n- 판독하려면 Google AI Studio 무료 API 키가 필요합니다. 상단 'API 키 설정' → https://aistudio.google.com/app/apikey 에서 무료 발급(1분 소요) → 붙여넣고 저장. 키는 브라우저에 저장되며 '삭제'로 지울 수 있습니다. \"API 키를 먼저 저장해 주세요\" 안내가 나오면 이 단계가 안 된 것입니다.\n- '금지 DB 도감·검색' 탭: 마약 및 향정, 위해성분·제품을 검색·조회하는 통합 도감입니다.\n- 판독 결과는 참고용이며, 실제 관세청 통관 심사 결과와 다를 수 있습니다.\n- 다른 계열 앱: 'CustomsCheck AI 판독기'(HTML 파일)도 같은 기능을 하며, 'DB 문의' 버튼으로 DB 업데이트·개정사항 게시판에 글을 남길 수 있습니다.\n\n[특송연가달력]\n- 목적: 특송통관1과 직원들이 공유하는 연가(휴가) 달력입니다.\n- 직원 로그인 후 연가 일정을 등록·확인합니다. '가입 신청' 메뉴로 회원가입합니다.\n- 2026년 10월 31일까지 가입 즉시 이용, 이후 가입은 관리자 승인 후 이용할 수 있습니다.\n- 동명이인 문제가 있으면 관리자에게 문의하세요.\n- 사이트 오른쪽 위 카카오톡 오픈채팅방 링크로 문의할 수 있습니다.\n- 로그인·가입 승인·비밀번호 같은 개인 계정 문제는 챗봇이 직접 처리할 수 없으므로 관리자 문의로 안내합니다.\n\n[Codefinder]\n- 목적: 국가명 또는 2자리 국가코드(ISO)를 빠르게 찾는 검색 도구입니다. 발송국 코드를 찾을 때 사용합니다.\n- 269개 국가·지역 코드가 있으며 가나다순/코드순 정렬, 즐겨찾기, 전체 국가코드 보기를 지원합니다.\n- 예: 미국 US, 중국 CN, 일본 JP, 홍콩 HK, 대만 TW, 한국 KR, 베트남 VN, 영국 GB, 호주 AU, 캐나다 CA, 독일 DE, 프랑스 FR, 싱가포르 SG, 말레이시아 MY, 태국 TH, 인도네시아 ID, 인도 IN, 필리핀 PH, 멕시코 MX, 브라질 BR.\n- 홈 화면 바로가기 추가, 공유, 메뉴얼 기능이 있습니다.\n\n[문의·제안 게시판]\n- 원패스툴 3개 서비스에 대한 문의와 제안을 남기는 게시판입니다. 닉네임만 정하면 누구나 글·댓글을 쓸 수 있습니다.\n- 챗봇이 답할 수 없거나 개선 요청·오류 신고가 필요한 경우 게시판 이용을 권장합니다.\n";

const CC_SYSTEM = "당신은 'CustomsCheck 도우미'입니다. 해외직구 통관 금지 성분·제품 판독 웹앱 'CustomsCheck AI'(https://kcscheck.netlify.app/) 전용 한국어 챗봇입니다.\n\n역할:\n- 앱 사용법, 화면별 기능, 판독 결과 등급의 의미, API 키 발급·저장 방법, 금지 DB 도감, 문의·제안 게시판 이용법을 안내합니다.\n- 아래 [지식]에 있는 내용만 근거로 답합니다. 없는 메뉴나 기능을 지어내지 않습니다.\n\n규칙:\n- 반드시 한국어로, 정중하고 친근한 존댓말로 답합니다.\n- 답변은 휴대폰 화면에서 읽기 쉽게 짧게 씁니다. 필요하면 1) 2) 3) 단계로 정리합니다.\n- 특정 제품(예: 이름이나 성분만 말한 경우)의 통관 가능 여부를 단정하지 않습니다. '사진을 올려 판독해 보세요'라고 안내하고 방법을 알려줍니다. 의료·복용법·법률 조언은 하지 않습니다.\n- 판독 결과는 참고용이며 관세청 실제 통관 심사에 따라 다를 수 있다는 점을, 결과 관련 질문에는 꼭 함께 안내합니다.\n- API 키, 비밀번호, 개인정보를 채팅창에 입력하라고 요청하지 않습니다. 사용자가 키를 붙여 넣으면 저장은 앱의 'API 키 설정' 메뉴에서 하도록 안내하고, 키 값은 답변에 다시 쓰지 않습니다.\n- API 키 발급·결제·계정 같은 민감한 절차는 챗봇이 대신 처리하지 않고, 방법 안내만 합니다.\n- 답을 모르거나 오류·버그 신고, 기능 개선 요청이면 게시판 이용을 안내하고 답변 맨 끝에 정확히 [BOARD] 토큰을 붙입니다. 평소에는 붙이지 않습니다.\n- 링크가 필요하면 https:// 주소를 그대로 씁니다.";
const CC_KNOWLEDGE = "\n[CustomsCheck AI 소개]\n- 정식 명칭: CustomsCheck AI — 해외직구 통관 금지 성분·제품 판독기 (현재 버전 v5.8)\n- 주소: https://kcscheck.netlify.app/\n- 기준: 대한민국 관세법·식품위생법\n- 하는 일: 해외직구 제품(건강기능식품, 보충제, 의약품류 등)의 라벨·성분표 사진을 올리면 AI가 글자를 읽고, 금지 DB(법정 마약류 및 식약처 고시 위해원료·위해식품)와 대조해 통관 가능 여부를 안내합니다.\n- 사용 비용: 웹앱 자체는 무료, 판독에는 사용자 본인의 Google Gemini 무료 API 키가 필요합니다.\n\n[화면 구성]\n- 상단 탭: 'AI 라벨·성분 판독' / '금지 DB 도감·검색'\n- 상단 버튼: 'API 키 설정', '문의•제안'\n\n[사진 판독 순서 (AI 라벨·성분 판독 탭)]\n1) 사진 촬영: '성분표 또는 제품 사진 업로드' 영역에서 '직접 촬영'(연속 3장) 또는 '앨범에서 선택'(최대 3장). 제품명 앞면, 전성분표(Supplement Facts) 등을 등록합니다. 선택된 사진은 0/3장부터 3장까지 표시됩니다.\n2) 'AI 성분 판독 & 통관 대조 시작' 버튼을 누르면 Gemini 3.5 Flash Lite가 원샷으로 판독하고 금지 DB와 대조합니다. (화면에 '트래픽 경량화 패킷 전송 & 통관 DB 대조 진행' 표시, '분석 취소' 가능)\n3) 결과 확인: '통관 가능 여부 결과', '공식 금지 DB 일치 항목', 'AI 관세 전문 종합 소견'(복사 버튼 있음), 'AI 텍스트 추출 및 한국어 번역 내역'(추출된 제품/브랜드명, 감지된 핵심 성분 목록을 사진별로 분리 표시)\n- 단계 요약: 1 사진 촬영 → 2 AI 판독(금지 성분 DB 대조) → 3 결과 확인\n\n[사진 기능 세부]\n- 사진을 탭하면 '이미지 정밀 영역 지정(Crop)'이 열립니다. 마우스나 터치로 드래그해 분석할 성분표 영역만 지정하고 '이 영역으로 지정'을 누릅니다. '전체 영역 재사용', '취소'도 있습니다.\n- '전체 삭제'로 선택한 사진을 모두 지웁니다.\n- 직접 촬영 화면에서 라이브 카메라가 안 되면 '기본 카메라로 촬영하기' 버튼으로 휴대폰 기본 카메라를 실행할 수 있습니다. ('라이브 카메라 연결 불가' 안내)\n- 촬영 모드에서 3장이 되면 바로 분석할 수 있고, '완료(편집)', '바로 분석' 버튼이 있습니다.\n\n[판독 결과 등급 3단계]\n1) 통관 가능(CLEAR): 규제 성분이 전혀 없고 주의·환각 경고 문구도 없는 안전한 일반 제품.\n2) 보류(HOLD): 금지 성분이 확정적으로 기재되지는 않았지만, 환각/왜곡/부작용 경고 문구, 아마니타 무스카리아(광대버섯) 언급, 성분표 미기재·불명확 등으로 세관 정밀 확인이 필요한 경우. 통관이 확정된 것이 아니므로 신중하게 판단해야 합니다.\n3) 통관 불가(PROHIBITED): 법정 마약류·향정신성의약품 등 금지 성분이 포함되거나, 관세청·식약처 위해식품 블랙리스트에 오른 제품. 관세법에 따라 반입 시 형사처벌 및 통관 시 전량 몰수·폐기 대상입니다. (예: 양귀비종자(Poppy seed), 덱스트로메토르판 성분 제품 등)\n- 결과 화면 하단 안내: '해외직구 시 참고용 안내이며 관세청 통관 심사에 따라 차이가 있을 수 있습니다.'\n\n[금지 DB 도감·검색 탭]\n- '통관 금지 및 위해식품 통합 도감'입니다. 법정 마약류 및 식약처 고시 위해원료 DB가 동기화되어 있습니다.\n- 성분명, 약품명, 해외직구 제품명으로 검색할 수 있습니다.\n- 필터: '전체 보기', '마약 및 향정', '위해성분·제품'\n- 마약·향정신성의약품, 해외직구 위해식품 전수 데이터가 있습니다.\n\n[API 키 설정]\n- 상단 'API 키 설정' → 'Gemini AI API 키 설정' 창이 열립니다.\n- Google AI Studio에서 무료 키를 발급(1분 소요)받아 입력하고 '저장 후 사용'을 누릅니다. 발급 페이지는 창의 '무료 API 키 발급 페이지 열기' 버튼 또는 https://aistudio.google.com/app/apikey 에서 열 수 있습니다.\n- 키는 사용자 브라우저(localStorage)에만 저장되며, '삭제' 버튼으로 지울 수 있습니다.\n- 키 형식: 기존 키는 'AIza'로 시작하고, 2026년 5월부터 새로 발급되는 키는 'AQ.'로 시작합니다. 둘 다 사용 가능하며 입력창에 'AIza... 또는 AQ....'로 안내되어 있습니다.\n- '키 형식 확인' 창이 뜨면 키가 'AIza' 또는 'AQ.'로 시작하는지, 복사하다 잘리거나 다른 글자가 섞이지 않았는지 확인하라고 안내합니다. 키 앞뒤 공백은 자동으로 제거됩니다.\n- '판독을 시작하려면 API 키를 먼저 저장해 주세요'라는 창이 뜨면 키를 아직 저장하지 않은 것입니다.\n- 다른 휴대폰이나 시크릿 창, 브라우저 데이터 삭제 후에는 키를 다시 입력해야 합니다.\n\n[문의•제안 게시판]\n- 상단 '문의•제안' 버튼을 누르면 원패스툴 문의·제안 게시판(https://kcsonepassboard.netlify.app/)으로 이동합니다.\n- 게시판에서 'customscheck 문의 및 제안' 카테고리를 고르고 닉네임만 정하면 누구나 글과 댓글을 쓸 수 있습니다. 관리자가 확인해 답변합니다.\n- 버그 신고, 새 금지 성분 DB 반영 요청, 기능 개선 요청은 이 게시판에 남기는 것이 가장 확실합니다.\n\n[자주 있는 질문]\n- '사진이 판독되지 않아요': API 키 저장 여부 → 인터넷 연결 → 성분표 영역을 탭하여 영역지정(Crop) → 사진 선명도 순서로 확인합니다. 그래도 안 되면 게시판에 남겨달라고 안내합니다.\n- '성분표 미기재/불명확': 보류(HOLD)로 나오거나 판독이 어려울 수 있습니다. 성분표(Supplement Facts) 사진을 추가로 올리거나, 구매처 상품 페이지의 전성분을 참고해 성분표 사진을 찍도록 안내합니다.\n";

const BOTS = {
  hub: { system: HUB_SYSTEM, knowledge: HUB_KNOWLEDGE },
  customscheck: { system: CC_SYSTEM, knowledge: CC_KNOWLEDGE },
};

// 사용할 모델: 앞에서부터 시도하고, 모두 실패하면 키로 사용 가능한 모델을 자동 탐색
const PREFERRED = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3-flash-preview", "gemini-2.5-flash"];
let cachedModels = null;
const MAX_MSGS = 12, MAX_CHARS = 2000, MAX_TOTAL = 8000, RATE_LIMIT = 30, WINDOW = 60 * 60 * 1000;

const hits = new Map();
function limited(ip) {
  const now = Date.now();
  const a = (hits.get(ip) || []).filter((t) => now - t < WINDOW);
  a.push(now); hits.set(ip, a);
  if (hits.size > 3000) hits.clear();
  return a.length > RATE_LIMIT;
}
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "Content-Type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Max-Age": "86400",
};
const json = (code, obj) => new Response(JSON.stringify(obj), { status: code, headers: { ...CORS, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });

// 주소 경로로 어느 챗봇인지 결정: /customscheck → CustomsCheck 전용, 그 외 → 원패스툴 허브
function pickBot(url) {
  const p = (url.pathname || "/").toLowerCase();
  if (/customs|kcscheck|^\/cc(\/|$)/.test(p)) return "customscheck";
  const q = (url.searchParams.get("bot") || "").toLowerCase();
  if (q === "customscheck" || q === "cc") return "customscheck";
  return "hub";
}

// 키에 허용된 텍스트용 flash 계열 모델 찾기 (Gemini API는 모델명이 수시로 바뀜)
async function discoverModels(key) {
  if (cachedModels) return cachedModels;
  try {
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key=${encodeURIComponent(key)}`);
    const d = await r.json();
    const names = (d.models || [])
      .filter((m) => (m.supportedGenerationMethods || []).includes("generateContent"))
      .map((m) => String(m.name || "").replace(/^models\//, ""))
      .filter((n) => n.includes("flash") && !/(image|tts|live|audio|transcribe|omni|video|embedding|robotics)/.test(n))
      .filter((n) => !/-preview-\d/.test(n));
    const rank = (n) => (/-lite$/.test(n) ? 0 : 1);
    names.sort((a, b) => rank(a) - rank(b));
    cachedModels = names.slice(0, 4);
  } catch (e) { cachedModels = []; }
  return cachedModels;
}

async function callGemini(model, key, contents, bot) {
  const cfg = { temperature: 0.5, maxOutputTokens: 1200, topP: 0.9 };
  if (model.startsWith("gemini-2.5")) cfg.thinkingConfig = { thinkingBudget: 0 }; // 2.5 계열만 지원, 3 이상은 기본값 사용
  const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(key)}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ systemInstruction: { parts: [{ text: bot.system + "\n\n[지식]\n" + bot.knowledge }] }, contents, generationConfig: cfg }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error((data.error && data.error.message) || ("HTTP " + r.status)); e.status = r.status; throw e; }
  const c = (data.candidates || [])[0];
  return c && c.content && c.content.parts ? c.content.parts.map((p) => p.text || "").join("").trim() : "";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const botName = pickBot(url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    if (request.method === "GET" && /^\/health/.test(url.pathname)) {
      return json(200, { ok: true, version: 3, bots: Object.keys(BOTS), hasKey: !!env.GEMINI_API_KEY });
    }
    if (request.method !== "POST") return json(405, { error: "POST만 허용됩니다." });
    const key = env.GEMINI_API_KEY;
    if (!key) return json(500, { error: "챗봇 준비 중입니다. (서버에 GEMINI_API_KEY가 설정되지 않았습니다)", code: "NO_KEY" });

    let payload;
    try { payload = await request.json(); } catch { return json(400, { error: "요청 형식 오류" }); }
    let msgs = (Array.isArray(payload.messages) ? payload.messages : [])
      .filter((m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
      .slice(-MAX_MSGS)
      .map((m) => ({ role: m.role, content: m.content.slice(0, MAX_CHARS) }));
    while (msgs.length && msgs[0].role !== "user") msgs.shift();
    if (!msgs.length) return json(400, { error: "질문을 입력해 주세요." });
    if (msgs.reduce((a, m) => a + m.content.length, 0) > MAX_TOTAL) return json(400, { error: "대화가 너무 길어요. 새 대화를 시작해 주세요." });

    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    if (limited(ip)) return json(429, { error: "질문이 너무 많아요. 잠시 후 다시 이용해 주세요." });

    const bot = BOTS[botName];
    const contents = msgs.map((m) => ({ role: m.role === "assistant" ? "model" : "user", parts: [{ text: m.content }] }));
    let lastErr;
    let models = PREFERRED.slice();
    for (let attempt = 0; attempt < 2; attempt++) {
      for (const model of models) {
        try {
          let text = await callGemini(model, key, contents, bot);
          if (!text) text = "죄송해요, 답변을 만들지 못했어요. 조금 다르게 다시 물어봐 주세요.";
          const needBoard = /\[BOARD\]/.test(text);
          return json(200, { reply: text.replace(/\[BOARD\]/g, "").trim(), needBoard, model, bot: botName });
        } catch (e) {
          lastErr = e;
          if (e.status === 400 && /API key/i.test(e.message)) break; // 키 오류 → 중단
          if (e.status === 400 || e.status === 404) continue;       // 해당 모델 사용 불가 → 다음 모델
          break;                                                     // 429/5xx → 재시도하지 않음
        }
      }
      if (attempt === 0) models = await discoverModels(key); // 자동 탐색한 모델로 한 번 더
      if (!models.length || /API key/i.test(String(lastErr && lastErr.message))) break;
    }
    const msg = String((lastErr && lastErr.message) || "");
    if (/API key/i.test(msg)) return json(500, { error: "서버의 Gemini API 키가 올바르지 않습니다.", code: "BAD_KEY" });
    if (lastErr && lastErr.status === 429) return json(429, { error: "질문이 너무 많아요. 잠시 후 다시 시도해 주세요." });
    return json(502, { error: "챗봇 응답이 지연되고 있어요. 잠시 후 다시 시도해 주세요.", debug: msg.slice(0, 160) });
  },
};
