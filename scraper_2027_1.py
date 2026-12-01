"""
윈썸어학원 영자신문 음원 + 단어/해석 수집기 v10 (2027 1학기)
- v9에서 바뀐 점
  · 매체 2개 → 3개 (NE Times 주간지, Junior 월간지, Junior 주간지)
  · 2027 1학기 진도표로 WEEKS_DATA 교체 (8주 / 56건)
  · 한 주차가 여러 호에 걸칠 때 지원 (월간지 "8~9월호" → 두 호의 기사 목록을 합쳐서 검색)
  · 출력 파일명 data-2027-1.js
- 로그인·기사 파싱 로직은 v8 그대로 (검증된 부분이라 미변경)
"""

import time
import re
import json
import os
import sys
import unicodedata
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from dotenv import load_dotenv

# Windows cp949 콘솔에서 이모지 출력 시 UnicodeEncodeError 방지
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8")
    except Exception: pass

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# ── 학기 정보 (data-2026-4.js 출력에 사용) ──────────────────────
# 주차 표기 단어. "Chapter" 또는 "Unit" 등.
# 화면 배지(Unit 1), 통계 라벨(UNITS), 다운로드 파일명에 모두 반영된다.
UNIT_WORD  = "Unit"

TERM_ID    = "2027-1"
TERM_LABEL = "2027 1학기"

# ── 매체별 설정 ────────────────────────────────────────────────
# tab/title/subtitle/badge/color 는 사이트 화면에 그대로 쓰임
MEDIA_CONFIG = {
    "netimes_weekly": {
        "label":     "NE Times 주간지",
        "index":     "https://www.netimes.co.kr/pages/times/index.asp",
        "reading":   "https://www.netimes.co.kr/pages/times/reading.asp",
        "tab":       "NE Times",
        "title":     "NE Times Weekly",
        "subtitle":  "영자신문 NE Times 주간지",
        "badge":     "1096–1099호",
        "color":     "#b91c1c",
        # NE Times는 호수 = newsseq (3·4학기에서 확인됨)
        "newsseq_map": {
            "1096호": ["1096"], "1097호": ["1097"],
            "1098호": ["1098"], "1099호": ["1099"],
        },
    },
    "junior_monthly": {
        "label":     "Junior 월간지",
        "index":     "https://www.netimes.co.kr/pages/junior/index.asp",
        "reading":   "https://www.netimes.co.kr/pages/junior/reading.asp",
        "tab":       "Junior M",
        "title":     "Junior Monthly",
        "subtitle":  "영자신문 Junior 월간지",
        "badge":     "8~9월호",
        "color":     "#15803d",
        # 월간지 newsseq는 호수와 무관한 통일 일련번호.
        # 2014년 08호 = 1 에서 매월 +1 (실측 확인: 2026년 05호=142, 06호=143, 08호=145)
        #   → 2026년 08호 = 145, 2026년 09호 = 146
        # "8~9월호" 주차는 두 호를 모두 검색해서 제목을 찾는다.
        "newsseq_map": {
            "8월호":   ["145"],
            "8~9월호": ["145", "146"],
        },
    },
    "junior_weekly": {
        "label":     "Junior 주간지",
        "index":     "https://www.netimes.co.kr/pages/weekjunior/index.asp",
        "reading":   "https://www.netimes.co.kr/pages/weekjunior/reading.asp",
        "tab":       "Junior W",
        "title":     "Junior Weekly",
        "subtitle":  "영자신문 Junior 주간지",
        "badge":     "151–154호",
        "color":     "#1d4ed8",
        # Junior 주간지도 호수 = newsseq (3학기에서 118~124로 확인됨)
        "newsseq_map": {
            "151호": ["151"], "152호": ["152"],
            "153호": ["153"], "154호": ["154"],
        },
    },
}

# ── 레벨별 구성 ────────────────────────────────────────────────
# 같은 기사를 쓰되, 레벨에 따라 보는 매체와 교재가 다르다.
#   초등: Junior 주간지(EN) + Junior 월간지(EI) + NE Times 주간지(EW)
#   중등: Junior 월간지(N) + NE Times 주간지(I)   ← Junior 주간지 없음
# 사이트 드롭다운에는 "2027 1학기 초등", "2027 1학기 중등" 으로 따로 뜬다.
LEVELS = [
    {
        "id":    TERM_ID + "-elem",
        "label": TERM_LABEL + " 초등",
        # (매체 키, 교재 코드, 표지 색)  ─ 순서가 곧 화면 탭 순서
        # 색은 교재 표지에서 뽑은 원색. 글자색은 사이트가 대비를 보고 자동으로 정한다.
        "media": [
            ("netimes_weekly", "EW", "#fb6406"),   # 표지 주황
            ("junior_monthly", "EI", "#fb327f"),   # 표지 분홍
            ("junior_weekly",  "EN", "#ffc400"),   # 표지 노랑
        ],
    },
    {
        "id":    TERM_ID + "-mid",
        "label": TERM_LABEL + " 중등",
        "media": [
            ("netimes_weekly", "I", "#fb6406"),    # 표지 주황
            ("junior_monthly", "N", "#1fb59d"),    # 표지 초록
        ],
    },
]

WEEKS_DATA = {
    "netimes_weekly": [
        {"week": "1주차", "issue": "1096호", "articles": ["Korea Launches 5th Nuri Rocket", "Korean Chicken Tops Fried Food List", "Korean Police Get a New Look"]},
        {"week": "2주차", "issue": "1096호", "articles": ["Italian PM Seeks Protection Against AI", "Five Generations, One Birthday", "Spain Holds Human Tower Competition"]},
        {"week": "3주차", "issue": "1097호", "articles": ["Kimjang Season Returns Across Korea", "Jamsugyo Bridge Goes Car-Free", "Korea’s First Red Panda Twins Debut"]},
        {"week": "4주차", "issue": "1097호", "articles": ["2026 Nobel Laureates Announced", "Firefighter Chases Sock World Record", "NY District Pushes School Start Later"]},
        {"week": "5주차", "issue": "1098호", "articles": ["Korea Slips in Fixed Internet Rankings", "Convenience Stores Hit the Road", "Naju Grows Bananas in Pots"]},
        {"week": "6주차", "issue": "1098호", "articles": ["Student Protests Erupt in France", "Library Book Returned After 43 Years", "Foam Fight at Scottish University"]},
        {"week": "7주차", "issue": "1099호", "articles": ["Korea’s Counterfeit Notes Fall Below 100", "Korea Tests Pork Belly Grilling Skills", "Teens Perform Arirang in Germany"]},
        {"week": "8주차", "issue": "1099호", "articles": ["Opting Out of Algorithms", "Central Park Carriage Rides to End", "Cake Picnics Spread Worldwide"]},
    ],
    "junior_monthly": [
        {"week": "1주차", "issue": "8월호", "articles": ["Korean Students Get Taller", "Report on UFOs"]},
        {"week": "2주차", "issue": "8월호", "articles": ["Unusual Water Sports", "Music for Different Seasons"]},
        {"week": "3주차", "issue": "8월호", "articles": ["Ancient Animals With Korean Names", "NBA Champions"]},
        {"week": "4주차", "issue": "8월호", "articles": ["Chimera Apple", "Toy Guns"]},
        {"week": "5주차", "issue": "8~9월호", "articles": ["Free Public Transportation", "Law Against Fixie Bikes"]},
        {"week": "6주차", "issue": "8~9월호", "articles": ["Census in India", "Smart Uses for Smartphones"]},
        {"week": "7주차", "issue": "8~9월호", "articles": ["Happy Birthday, Winnie the Pooh!", "How Fast Can Humans Go?"]},
        {"week": "8주차", "issue": "8~9월호", "articles": ["Hospital for Plants", "Studying in Cafés"]},
    ],
    "junior_weekly": [
        {"week": "1주차", "issue": "151호", "articles": ["Shark Stranded in a Busan Waterway", "Chat Checkouts"]},
        {"week": "2주차", "issue": "151호", "articles": ["Nature’s Comeback", "‘Invisibility Cloak’ That Fools AI"]},
        {"week": "3주차", "issue": "151호", "articles": ["Incheon Airport Turns 25", "Stop Time vs. Rewind It"]},
        {"week": "4주차", "issue": "152호", "articles": ["More Koreans Use Google App", "Our Changing Zoos"]},
        {"week": "5주차", "issue": "152호", "articles": ["Bolivia", "Studying in the Morning or in the Evening"]},
        {"week": "6주차", "issue": "153호", "articles": ["Korean Exports Top 800 Billion Dollars", "2026 Nobel Prizes"]},
        {"week": "7주차", "issue": "153호", "articles": ["The Power of Pink in Ancient Rome", "Laika the Cosmonaut"]},
        {"week": "8주차", "issue": "154호", "articles": ["Capybara Triplets Born", "Protests in France"]},
    ],
}


def normalize(s):
    # 발음기호(ñ, é 등)를 기본 글자로 분해해서 남긴다.
    # 이 처리가 없으면 "El Niño" → "el nio" 가 되어 사이트의 "El Nino"와 매칭 실패.
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


# ── 크롬 프로필 설정 ──────────────────────────────────────────
# 스크래퍼 전용 크롬 프로필을 작업 폴더 안에 따로 둔다.
#  · 평소 쓰는 크롬과 충돌하지 않는다 (수집 중에도 브라우저를 써도 됨)
#  · 한 번 로그인해두면 쿠키가 남아 다음부터 로그인 단계가 없다
#  · 능률이 로그인 폼을 바꿔도 영향을 받지 않는다
#
# 처음 한 번만:  python scraper_2027_1.py login
#   → 크롬이 열리면 직접 로그인하고, 터미널로 돌아와 엔터를 누른다.
# 그다음부터:    python scraper_2027_1.py
USE_CHROME_PROFILE = True

CHROME_USER_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chrome_profile")


def get_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    if USE_CHROME_PROFILE:
        os.makedirs(CHROME_USER_DATA, exist_ok=True)
        options.add_argument(f"--user-data-dir={CHROME_USER_DATA}")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        print(f"  ℹ️ 전용 크롬 프로필: {CHROME_USER_DATA}")
    return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)


def is_logged_in(driver):
    """능률 메인에서 로그인 상태인지 확인한다."""
    driver.get("https://www.netimes.co.kr")
    time.sleep(3)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass
    src = driver.page_source
    return ("로그아웃" in src) or ("logout" in src.lower())


def run_login():
    """전용 프로필에 수동으로 로그인해서 쿠키를 저장한다. 처음 한 번만 실행."""
    driver = get_driver()
    try:
        driver.get("https://www.netimes.co.kr")
        print()
        print("=" * 55)
        print("  열린 크롬 창에서 능률 사이트에 직접 로그인하세요.")
        print("  로그인 후 기사 하나를 열어 실제로 보이는지 확인하세요.")
        print("  확인했으면 이 터미널로 돌아와 엔터를 누르세요.")
        print("=" * 55)
        input()
        if is_logged_in(driver):
            print("✅ 로그인 상태 저장 완료. 이제 python scraper_2027_1.py 로 수집하세요.")
        else:
            print("⚠️ 로그인 상태를 확인하지 못했습니다. 다시 시도해 주세요.")
    finally:
        driver.quit()


def dump_login_page(driver):
    """로그인 폼 구조를 그대로 출력한다. 페이지가 또 바뀌었을 때 원인 파악용."""
    print("  🔎 현재 주소:", driver.current_url)
    print("  🔎 페이지의 input 요소:")
    for el in driver.find_elements(By.CSS_SELECTOR, "input"):
        try:
            print("      name=%r id=%r type=%r placeholder=%r 보임=%s" % (
                el.get_attribute("name"), el.get_attribute("id"),
                el.get_attribute("type"), el.get_attribute("placeholder"),
                el.is_displayed()))
        except Exception:
            pass
    print("  🔎 버튼 요소:")
    for b in driver.find_elements(By.CSS_SELECTOR, "button, input[type='submit'], a"):
        try:
            txt = (b.text or "").strip()
            if txt and len(txt) < 25:
                print("      <%s> %r class=%r" % (b.tag_name, txt, b.get_attribute("class")))
        except Exception:
            pass


def _visible(els):
    out = []
    for e in els:
        try:
            if e.is_displayed():
                out.append(e)
        except Exception:
            pass
    return out


def find_id_field(driver):
    """아이디 입력칸 찾기. 이름이 바뀌어도 되도록 여러 후보를 순서대로 시도."""
    for sel in ["input[name='userid']", "input[name='USERID']", "input[name='id']",
                "input[name='user_id']", "input[name='loginId']", "input[name='mem_id']",
                "input[type='email']"]:
        els = _visible(driver.find_elements(By.CSS_SELECTOR, sel))
        if els:
            return els[0]
    # 마지막 수단: 화면에 보이는 첫 번째 텍스트 입력칸
    els = _visible(driver.find_elements(By.CSS_SELECTOR, "input[type='text']"))
    return els[0] if els else None


def find_pw_field(driver):
    """비밀번호 입력칸 찾기. 이름이 아니라 type='password' 속성으로 찾으므로
       폼 개편으로 name이 바뀌어도 계속 동작한다."""
    els = _visible(driver.find_elements(By.CSS_SELECTOR, "input[type='password']"))
    return els[0] if els else None


def login(driver):
    driver.get("https://www.netimes.co.kr")
    time.sleep(2)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass

    driver.get("https://members.neungyule.com/pages/t_member/login.asp?Domain=www.netimes.co.kr&WHEREJOIN=46&FNUM=1")
    time.sleep(3)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass

    id_field = find_id_field(driver)
    if id_field is None:
        print("  ❌ 아이디 입력칸을 찾지 못했습니다.")
        dump_login_page(driver)
        raise RuntimeError("로그인 폼 구조가 바뀌었습니다. 위 출력을 확인하세요.")

    id_field.clear()
    id_field.send_keys(os.getenv("NETIMES_ID"))
    time.sleep(0.5)

    pw_field = find_pw_field(driver)

    # 아이디를 먼저 입력하고 다음 단계로 넘어가는 2단계 로그인일 수 있다.
    if pw_field is None:
        print("  ℹ️ 비밀번호 칸이 아직 없음 — 2단계 로그인으로 보고 다음 단계로 진행")
        try:
            id_field.send_keys(Keys.RETURN)
        except Exception:
            pass
        time.sleep(3)
        pw_field = find_pw_field(driver)

    if pw_field is None:
        print("  ❌ 비밀번호 입력칸을 찾지 못했습니다.")
        dump_login_page(driver)
        raise RuntimeError("로그인 폼 구조가 바뀌었습니다. 위 출력을 확인하세요.")

    pw_field.clear()
    pw_field.send_keys(os.getenv("NETIMES_PW"))
    time.sleep(0.5)

    # 제출: 버튼 클릭을 먼저 시도한다.
    # 자바스크립트 기반 폼은 엔터로 제출되지 않는 경우가 있어서, 클릭이 더 확실하다.
    submitted = False
    for sel in ["input[type='submit']", "button[type='submit']",
                ".btn_login", "a.btn_login", ".login_btn", "#btnLogin"]:
        els = _visible(driver.find_elements(By.CSS_SELECTOR, sel))
        if els:
            try:
                els[0].click()
                submitted = True
                print(f"  ℹ️ 로그인 버튼 클릭: {sel}")
                break
            except Exception:
                pass

    if not submitted:
        # 텍스트가 '로그인'인 버튼/링크 찾기
        for el in _visible(driver.find_elements(By.CSS_SELECTOR, "button, a, input[type='image']")):
            try:
                txt = (el.text or "") + (el.get_attribute("value") or "") + (el.get_attribute("alt") or "")
                if "로그인" in txt or "login" in txt.lower():
                    el.click()
                    submitted = True
                    print("  ℹ️ 로그인 버튼 클릭: 텍스트 매칭")
                    break
            except Exception:
                pass

    if not submitted:
        print("  ℹ️ 제출 버튼을 못 찾아 엔터로 제출")
        try:
            pw_field.send_keys(Keys.RETURN)
        except Exception:
            pass

    time.sleep(5)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass
    driver.get("https://www.netimes.co.kr")
    time.sleep(3)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass

    # 로그인 성공 여부 확인.
    # 로그인 페이지에 그대로 남아 있거나 비밀번호 칸이 여전히 보이면 제출이 실패한 것이다.
    if "members.neungyule" in driver.current_url or find_pw_field(driver) is not None:
        print("  ❌ 로그인 페이지를 벗어나지 못했습니다 — 제출이 안 된 것으로 보입니다.")
        dump_login_page(driver)
        raise RuntimeError("로그인 제출 실패. 위 출력을 확인하세요.")

    src = driver.page_source
    if "로그아웃" in src or "logout" in src.lower():
        print("✅ 로그인 완료")
    else:
        print("⚠️ 로그아웃 표시를 못 찾았습니다. 로그인이 안 되었을 수 있습니다.")


def discover_newsseq(driver, index_url, label):
    """
    index 페이지에서 사용 가능한 newsseq 값을 전부 뽑아 출력한다.
    월간지처럼 호수와 newsseq가 다른 매체의 값을 확인할 때 사용.
    """
    print(f"\n{'='*55}")
    print(f"🔍 [{label}] newsseq 탐색 — {index_url}")
    driver.get(index_url)
    time.sleep(2.5)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass

    found = []
    html = driver.page_source

    # 1) 지난호 목록 — <li onclick="...newsseq=N...">[2026년 06호] 2026.06.01</li> 구조
    for seq, label in re.findall(r"newsseq=(\d+)[^>]*>([^<]*)", html):
        label = label.strip()
        if label:
            found.append((label, seq, "list"))

    # 2) select > option 방식 (매체에 따라 이 구조일 수 있음)
    for op in driver.find_elements(By.CSS_SELECTOR, "option"):
        val = (op.get_attribute("value") or "").strip()
        txt = (op.text or "").strip()
        if val and re.fullmatch(r"\d{1,5}", val) and txt:
            found.append((txt, val, "option"))

    # 중복 제거 (seq 기준, 라벨 있는 것 우선)
    seen = {}
    for label, seq, how in found:
        if seq not in seen:
            seen[seq] = (label, seq, how)
    found = sorted(seen.values(), key=lambda x: int(x[1]), reverse=True)

    if found:
        print(f"  발견 {len(found)}건 — 최신순 상위 12개")
        for label, seq, how in found[:12]:
            print(f"    newsseq={seq:>5s}  {label[:34]}   [{how}]")
    else:
        print("  ⚠️ newsseq를 못 찾음. page_source 원문 일부:")
        for m in list(re.finditer(r".{30}newsseq.{50}", html))[:8]:
            print("    ", m.group(0).replace("\n", " "))

    return found


def get_title_seq_map(driver, index_url, newsseq):
    """index 페이지에서 { 정규화된_제목: seq } 딕셔너리 반환"""
    url = f"{index_url}?newsseq={newsseq}"
    driver.get(url)
    time.sleep(2.5)
    try: driver.switch_to.alert.dismiss(); time.sleep(1)
    except: pass

    title_seq = {}
    try:
        for a in driver.find_elements(By.CSS_SELECTOR, "a.txt"):
            href = a.get_attribute("href") or ""
            text = a.text.strip()
            m = re.search(r'seq=(\d+)', href)
            if m and text and len(text) > 2:
                title_seq[normalize(text)] = m.group(1)
    except Exception as e:
        print(f"     ⚠️  index 파싱 오류: {e}")

    return title_seq


def scrape_article_data(driver, reading_url, seq, expected_title):
    """기사 페이지에서 음원 URL + 단어/해석 추출"""
    driver.get(f"{reading_url}?seq={seq}")
    time.sleep(2.0)
    try:
        al = driver.switch_to.alert
        msg = al.text
        al.dismiss()
        print(f"     🔔 경고창: {msg}")
        return None
    except:
        pass

    cur = driver.current_url
    if any(x in cur for x in ["login", "members.neungyule"]):
        return None

    # ── 음원 URL ──────────────────────────────────────────────
    audio_url = ""
    try:
        a = driver.find_element(By.TAG_NAME, "audio")
        audio_url = a.get_attribute("src") or ""
    except: pass

    if not audio_url:
        try:
            src = driver.page_source
            mp3s = re.findall(r'(https?://upfile\.neungyule\.com/[^\s\'"<>]+?\.mp3)', src)
            body = [m for m in mp3s if "word" not in m.lower()]
            if body: audio_url = body[0]
        except: pass

    if not audio_url:
        try:
            links = driver.find_elements(By.CSS_SELECTOR, 'a[href$=".mp3"]')
            if links: audio_url = links[0].get_attribute("href") or ""
        except: pass

    # ── 단어/해석 ─────────────────────────────────────────────
    vocabulary = []
    try:
        rows = driver.find_elements(
            By.CSS_SELECTOR, "#word1 table#div_wordarea tbody tr"
        )
        for row in rows:
            try:
                eng_div = row.find_element(By.CSS_SELECTOR, "div[id^='word_area_eng_']")
                eng = eng_div.text.strip()
            except:
                eng = ""
            try:
                kor_td = row.find_element(By.CSS_SELECTOR, "td.tc")
                kor = kor_td.text.strip()
            except:
                kor = ""
            if eng:
                vocabulary.append({"word": eng, "meaning": kor})
    except Exception as e:
        print(f"     ⚠️  단어 수집 실패: {e}")

    # ── 번역 ──────────────────────────────────────────────────
    translation = ""
    try:
        translation = driver.execute_script("""
            var el = document.querySelector('#word2 .scroll_box div');
            if (!el) return '';
            var html = el.innerHTML;
            html = html.replace(/<b>/gi, '##BOLD##');
            html = html.replace(/<\\/b>/gi, '##/BOLD##');
            html = html.replace(/<br\\s*\\/?>/gi, '\\n');
            html = html.replace(/<[^>]+>/g, '');
            html = html.replace(/##BOLD##/g, '<b>');
            html = html.replace(/##\\/BOLD##/g, '</b>');
            return html.trim();
        """)
    except:
        pass

    return {
        "seq":         seq,
        "title":       expected_title,
        "audio_url":   audio_url,
        "vocabulary":  vocabulary,
        "translation": translation,
    }


def is_seq_based(weeks):
    """WEEKS_DATA articles가 dict(seq 포함) 방식인지 확인"""
    for wk in weeks:
        for art in wk["articles"]:
            if isinstance(art, dict):
                return True
    return False


def write_term_js(result, path):
    """사이트에 바로 올릴 수 있는 data-2027-1.js 생성.
       기사 데이터는 한 번만 쓰고, 초등·중등이 그것을 함께 참조한다."""
    data_var = "DATA_" + TERM_ID.replace("-", "_")

    lines = [
        f"// 윈썸어학원 영자신문 학습 플랜 — {TERM_LABEL}",
        "// ─────────────────────────────────────────────",
        "//  이 파일은 스크래퍼가 자동 생성합니다. 손으로 고치지 마세요.",
        "//  다시 만들려면: python scraper_2027_1.py",
        "//  초등·중등이 같은 기사 데이터를 공유합니다.",
        "// ─────────────────────────────────────────────",
        "",
        f"const {data_var} = " + json.dumps(result, ensure_ascii=False, indent=2) + ";",
        "",
    ]

    for lv in LEVELS:
        media = []
        for key, code, color in lv["media"]:
            if key not in result:
                continue
            cfg = MEDIA_CONFIG[key]
            media.append({
                "key":      key,
                # 탭 이름 뒤에 교재 코드를 붙인다. 예) "Junior M(EI)"
                "tab":      f"{cfg['tab']}({code})",
                "title":    cfg["title"],
                "subtitle": cfg["subtitle"],
                "badge":    cfg["badge"],
                "color":    color,
            })

        lines.append("registerTerm({")
        lines.append(f'  "id": {json.dumps(lv["id"], ensure_ascii=False)},')
        lines.append(f'  "label": {json.dumps(lv["label"], ensure_ascii=False)},')
        # 주차 표기 단어. 생략하면 사이트가 "Chapter" 를 쓴다.
        lines.append(f'  "unitWord": {json.dumps(UNIT_WORD, ensure_ascii=False)},')
        lines.append('  "media": ' + json.dumps(media, ensure_ascii=False, indent=2).replace("\n", "\n  ") + ",")
        lines.append(f'  "data": {data_var}')
        lines.append("});")
        lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def run():
    here      = os.path.dirname(__file__)
    json_path = os.path.join(here, "winsome_data_2027_1.json")
    js_path   = os.path.join(here, "data-2027-1.js")
    result = {}

    driver = get_driver()

    try:
        if USE_CHROME_PROFILE:
            if is_logged_in(driver):
                print("✅ 크롬 프로필에 이미 로그인되어 있습니다 — 로그인 단계 생략")
            else:
                print("  ⚠️ 전용 프로필에 로그인 흔적이 없습니다.")
                print("     먼저 'python scraper_2027_1.py login' 으로 한 번 로그인해 주세요.")
                raise RuntimeError("로그인되지 않은 프로필")
        else:
            login(driver)

        for media_key, config in MEDIA_CONFIG.items():
            print(f"\n{'='*55}")
            print(f"🔍 [{config['label']}] 수집 시작")

            weeks = WEEKS_DATA[media_key]
            scraped_cache = {}

            if is_seq_based(weeks):
                print(f"  📌 seq 직접 지정 방식")
                for wk in weeks:
                    for art in wk["articles"]:
                        title = art["title"]; seq = art["seq"]
                        nt = normalize(title)
                        if nt in scraped_cache:
                            continue
                        print(f"  🔎 {title[:45]} → seq={seq}")
                        data = scrape_article_data(driver, config["reading"], seq, title)
                        if data:
                            icon = "🎵" if data["audio_url"] else "📄"
                            print(f"     {icon} 완료 | 단어 {len(data['vocabulary'])}개")
                            scraped_cache[nt] = data
                        else:
                            print(f"     ⚠️  실패: {title}")
                            scraped_cache[nt] = {"title": title, "audio_url": "", "vocabulary": [], "translation": ""}
                        time.sleep(0.3)
            else:
                newsseq_map = config["newsseq_map"]

                needed = {}
                for wk in weeks:
                    issue = wk["issue"]
                    needed.setdefault(issue, [])
                    for title in wk["articles"]:
                        if title not in needed[issue]:
                            needed[issue].append(title)

                for issue, titles in needed.items():
                    nsq_list = newsseq_map.get(issue)
                    if not nsq_list:
                        print(f"\n  ❌ {issue}: newsseq 미지정 — discover 모드로 확인 필요")
                        continue

                    # 한 주차가 여러 호에 걸치는 경우(예: "8~9월호") 각 호의 목록을 합친다
                    print(f"\n  📰 {issue} (newsseq={', '.join(nsq_list)})")
                    title_seq_map = {}
                    for nsq in nsq_list:
                        part = get_title_seq_map(driver, config["index"], nsq)
                        print(f"     newsseq={nsq} → {len(part)}개")
                        for k, v in part.items():
                            title_seq_map.setdefault(k, v)
                    print(f"     index 합계: {len(title_seq_map)}개")

                    if len(title_seq_map) == 0:
                        print(f"     ⚠️ 기사 목록이 비었음 — newsseq가 틀렸을 수 있음")

                    for title in titles:
                        nt  = normalize(title)
                        seq = title_seq_map.get(nt)
                        if not seq:
                            for k, v in title_seq_map.items():
                                if nt in k or k in nt:
                                    seq = v; break

                        if not seq:
                            print(f"     ❌ seq 못 찾음: {title}")
                            scraped_cache[nt] = {"title": title, "audio_url": "", "vocabulary": [], "translation": ""}
                            continue

                        print(f"     🔎 {title[:45]} → seq={seq}")
                        data = scrape_article_data(driver, config["reading"], seq, title)
                        if data:
                            icon = "🎵" if data["audio_url"] else "📄"
                            print(f"     {icon} 완료 | 단어 {len(data['vocabulary'])}개")
                            scraped_cache[nt] = data
                        else:
                            print(f"     ⚠️  실패: {title}")
                            scraped_cache[nt] = {"title": title, "audio_url": "", "vocabulary": [], "translation": ""}
                        time.sleep(0.3)

            # ── 결과 조립 ──────────────────────────────────────
            print(f"\n  🔗 결과 조립 중...")
            matched_weeks = []
            ok = fail = 0
            total = sum(len(w["articles"]) for w in weeks)

            for wk in weeks:
                arts = []
                for art in wk["articles"]:
                    title = art["title"] if isinstance(art, dict) else art
                    nt    = normalize(title)
                    cached = scraped_cache.get(nt)
                    if cached and cached.get("audio_url"):
                        arts.append({
                            "title":       title,
                            "audio_url":   cached["audio_url"],
                            "vocabulary":  cached.get("vocabulary", []),
                            "translation": cached.get("translation", ""),
                        })
                        ok += 1
                    elif cached:
                        arts.append({
                            "title":       title,
                            "audio_url":   "",
                            "vocabulary":  cached.get("vocabulary", []),
                            "translation": cached.get("translation", ""),
                        })
                        fail += 1
                    else:
                        arts.append({"title": title, "audio_url": "", "vocabulary": [], "translation": ""})
                        fail += 1

                matched_weeks.append({
                    "week":     wk["week"],
                    "issue":    wk["issue"],
                    "articles": arts,
                })

            result[media_key] = matched_weeks
            print(f"  📊 음원 매칭: {ok}/{total}")

            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            write_term_js(result, js_path)
            print(f"  💾 중간 저장 완료")

    finally:
        driver.quit()

    # ── 최종 요약 ──────────────────────────────────────────────
    print(f"\n{'='*55}")
    for key, weeks in result.items():
        total = sum(len(w["articles"]) for w in weeks)
        aud   = sum(1 for w in weeks for a in w["articles"] if a["audio_url"])
        voc   = sum(1 for w in weeks for a in w["articles"] if a["vocabulary"])
        trn   = sum(1 for w in weeks for a in w["articles"] if a["translation"])
        print(f"  {MEDIA_CONFIG[key]['label']:16s} 기사 {total:3d} | 음원 {aud:3d} | 단어 {voc:3d} | 번역 {trn:3d}")
    print(f"\n✅ JSON: {json_path}")
    print(f"✅ 사이트용: {js_path}  ← 이 파일을 winsome-plan 저장소에 업로드")
    return result


def run_discover():
    driver = get_driver()
    try:
        if USE_CHROME_PROFILE:
            print("로그인 상태:", "확인됨" if is_logged_in(driver) else "확인 안 됨")
        else:
            login(driver)
        for key, cfg in MEDIA_CONFIG.items():
            discover_newsseq(driver, cfg["index"], cfg["label"])
    finally:
        driver.quit()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "login":
        run_login()
    elif mode == "discover":
        run_discover()
    else:
        run()
